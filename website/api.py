"""
POST /api/articles, where the articles repository's GitHub Action publishes. A
bearer token is the only way in: there is no session, so no CSRF token either.
Every answer is JSON, with an `errors` list when the request was refused.
"""

from datetime import UTC, datetime

from flask import Blueprint, request, url_for

import settings
from website import auth, cache, preview, publish, saving
from website.db import ArticleAdmin

bp = Blueprint('api', __name__)

articles = ArticleAdmin()
uploader = publish.upload_to_blob
purge = cache.purge_pages


def clock() -> datetime:
    return datetime.now(UTC)


@bp.before_request
def require_token():
    """Runs before the body is read, so a stranger can't make the site parse it."""
    if not auth.valid_publish_token(request.headers.get('Authorization', '')):
        return (
            {'errors': ['The publish token is missing or wrong.']},
            401,
            {'WWW-Authenticate': 'Bearer'},
        )


@bp.errorhandler(413)
def too_large(_error):
    limit_mb = settings.MAX_UPLOAD_BYTES / 1_000_000
    return {'errors': [f'The request is over {limit_mb:g} MB.']}, 413


@bp.route('/articles', methods=['POST'])
def save_article():
    """Creates the article, or updates the one that already has this slug."""
    slug = request.form.get('slug', '').strip()
    markdown_file = request.files.get('markdown')

    errors = []
    if not slug:
        errors.append('The slug field is missing.')
    if markdown_file is None:
        errors.append('The markdown file is missing.')
    if errors:
        return {'errors': errors}, 400

    covers = publish.read_uploads(request.files.getlist('cover'))
    existing = articles.get_by_slug(slug.lower())
    result = saving.save_article(
        saving.Submission(
            markdown=markdown_file.read(),
            images=publish.read_uploads(request.files.getlist('images[]')),
            cover=covers[0] if covers else None,
            slug=slug,
        ),
        existing,
        articles=articles,
        uploader=uploader,
        purge=purge,
        now=clock(),
    )
    if result.errors:
        return {'errors': result.errors}, 502 if result.upload_failed else 400

    warnings = list(result.warnings)
    if existing and existing['hidden']:
        warnings.append('The article is hidden. Show it again in the admin.')
    if result.cache_error:
        warnings.append(result.cache_error)

    slug = result.values['slug']
    answer = {
        'id': result.article_id,
        'slug': slug,
        'url': settings.SITE_URL + url_for('pages.article', slug=slug),
        'created': existing is None,
        'warnings': warnings,
    }
    hidden = bool(existing and existing['hidden'])
    if result.published > clock() and not hidden:
        answer['preview_url'] = preview.url(slug)
    return answer, 200 if existing else 201
