"""
Saves an article: checks what was sent, uploads its images, renders it, writes
the row and clears the site cache. The admin form and POST /api/articles both
come through here, so an article is the same whichever way it arrives.
"""

import logging
from datetime import datetime
from typing import NamedTuple

from psycopg.errors import UniqueViolation

import settings
from website import cache, publish

log = logging.getLogger(__name__)


class Submission(NamedTuple):
    """
    What was sent. A value given here wins over the front matter, and one left
    empty is read from it.
    """

    # The raw .md file. None keeps the text the article already has.
    markdown: bytes | None
    images: list[publish.Upload]
    cover: publish.Upload | None = None
    slug: str = ''
    title: str = ''
    description: str = ''
    tags: str = ''
    date: str = ''


class SaveResult(NamedTuple):
    # The values as they were understood, to fill the form in again.
    values: dict
    errors: list[str] = []
    warnings: list[str] = []
    # None when there are errors: nothing was saved.
    article_id: int | None = None
    published: datetime | None = None
    # The files were fine but Vercel Blob wasn't, so trying again may work.
    upload_failed: bool = False
    # Why the site cache couldn't be cleared. The save stands all the same.
    cache_error: str | None = None


def save_article(
    sent: Submission,
    existing: dict | None,
    *,
    articles,
    uploader,
    purge,
    now: datetime,
) -> SaveResult:
    """
    Creates an article, or updates `existing`. Checks everything first and
    uploads images only once nothing is wrong, so a rejected article leaves no
    files behind.
    """
    errors = []

    markdown = None
    if sent.markdown is not None:
        try:
            markdown = publish.normalise_newlines(sent.markdown.decode('utf-8-sig'))
        except UnicodeDecodeError:
            errors.append('The Markdown file is not UTF-8 text.')
    elif existing is None or not existing['body_md']:
        errors.append("Choose the article's .md file.")

    fields = publish.front_matter(markdown) if markdown else {}
    # The series and the video live only in the front matter, so an edit that
    # sends no file keeps reading them from the text the article already has.
    source = markdown if markdown is not None else (existing or {}).get('body_md')
    source_fields = publish.front_matter(source or '')
    place, series_errors = publish.parse_series(source_fields)
    video_url, video_errors = publish.parse_video(source_fields)
    errors += series_errors + video_errors
    title = sent.title.strip() or publish.field_text(fields, 'titulo')
    description = sent.description.strip() or publish.field_text(fields, 'descricao')
    tags = publish.parse_tags(sent.tags) or publish.parse_tags(fields.get('tags', ''))
    typed_date = sent.date.strip()
    typed_when = publish.parse_date(typed_date)
    if typed_date and typed_when is None:
        errors.append(f'"{typed_date}" is not a date and time.')
    published = publish_time(
        typed_when or publish.parse_date(fields.get('data', '')), existing, now
    )
    slug = sent.slug.strip().lower() or publish.slugify(title)

    values = {
        'title': title,
        'slug': slug,
        'description': description,
        'tags': ', '.join(tags),
        'date': (
            publish.form_datetime(published)
            if typed_when or not typed_date
            else typed_date
        ),
    }

    if not title:
        errors.append('The title is empty.')
    if not publish.SLUG.match(slug):
        errors.append('The slug may only have lowercase letters, digits and dashes.')
    elif articles.slug_taken(slug, existing['id'] if existing else None):
        errors.append(f'Another article already uses the slug "{slug}".')
    if markdown is not None and not publish.body_without_front_matter(markdown).strip():
        errors.append('The Markdown file has no text after the front matter.')

    errors += image_errors(sent.images, sent.cover)
    if errors:
        return SaveResult(values, errors)

    old = existing or {}
    old_body = old.get('body_md') or ''
    body = markdown if markdown is not None else old_body
    known = publish.stored_images(old_body)
    uploaded = publish.stored_urls(old_body)
    if old.get('image_url'):
        uploaded.append(old['image_url'])

    cover = None
    try:
        for upload in sent.images:
            known[publish.image_key(upload.filename)] = publish.store_image(
                upload, slug, uploader, uploaded
            )
        if sent.cover:
            cover = publish.store_image(sent.cover, slug, uploader, uploaded)
    except Exception:
        log.exception('image upload failed')
        errors.append('Uploading the images to Vercel Blob failed. Try again.')
        return SaveResult(values, errors, upload_failed=True)

    body, missing = publish.link_images(body, known)
    row = publish.rendered_fields(body) | {
        'title': title,
        'slug': slug,
        'description': description,
        'tags': tags,
        'image_url': cover.url if cover else old.get('image_url'),
        'image_width': cover.width if cover else old.get('image_width'),
        'image_height': cover.height if cover else old.get('image_height'),
        'series': place.series,
        'series_order': place.order,
        'video_url': video_url,
        'created_at': published,
    }

    try:
        if existing:
            article_id = existing['id']
            articles.update(article_id, row)
        else:
            article_id = articles.create(row)
    except UniqueViolation:
        errors.append(f'Another article already uses the slug "{slug}".')
        return SaveResult(values, errors)

    return SaveResult(
        values,
        warnings=save_warnings(
            fields, description, row['body_html'], missing, place.series
        ),
        article_id=article_id,
        published=published,
        cache_error=cache.try_purge(purge),
    )


def image_errors(
    images: list[publish.Upload], cover: publish.Upload | None
) -> list[str]:
    errors = []
    for upload in [*images, cover] if cover else images:
        try:
            content_type, _, _ = publish.inspect_image(upload)
        except publish.ImageError as error:
            errors.append(f'{error}.')
            continue

        # Link previews on social sites and in chat apps don't show SVG.
        if upload is cover and content_type == publish.SVG_TYPE:
            errors.append(
                f'{upload.filename} is an SVG; the cover has to be PNG, JPEG, '
                'WebP or GIF.'
            )

    return errors


def publish_time(
    when: publish.PublishDate | None, existing: dict | None, now: datetime
) -> datetime:
    """
    When the article goes live. The same date and time as before keeps the exact
    moment, and with it the order. No date at all keeps the article's, or
    publishes a new one now.
    """
    if existing and (
        when is None or publish.same_publish_date(when, existing['created_at'])
    ):
        return existing['created_at']
    if when is None:
        return now.replace(microsecond=0)

    return publish.publish_datetime(when, now)


def save_warnings(
    fields: dict,
    description: str,
    body_html: str,
    missing: list[str],
    series: str | None = None,
) -> list[str]:
    """Things worth a second look that don't stop the save."""
    warnings = []
    if missing:
        warnings.append(
            f'No image uploaded for {", ".join(missing)}. Add it through Edit.'
        )

    status = publish.field_text(fields, 'status')
    if status and status != publish.READY_STATUS:
        warnings.append(
            f'The front matter says status: {status}, not {publish.READY_STATUS}.'
        )

    if len(description) > publish.DESCRIPTION_LIMIT:
        warnings.append(
            f'The description has {len(description)} characters; search engines '
            f'cut it at about {publish.DESCRIPTION_LIMIT}.'
        )

    if series and series not in settings.SERIES:
        warnings.append(
            f'The series "{series}" is not in settings.SERIES, so the site shows '
            'its slug as its name.'
        )

    if publish.has_math_errors(body_html):
        warnings.append('An equation could not be converted; it shows as TeX.')

    return warnings
