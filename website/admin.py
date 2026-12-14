"""
The admin area under /admin: sign in, then publish, edit, hide and delete
articles by uploading their Markdown file and images. create_app() marks every response
here private and no-store.
"""

from datetime import UTC, datetime

from flask import (
    Blueprint,
    abort,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

import settings
from website import auth, cache, preview, publish, saving
from website.db import AdminUsers, ArticleAdmin

bp = Blueprint('admin', __name__)

users = AdminUsers()
articles = ArticleAdmin()
uploader = publish.upload_to_blob
purge = cache.purge_pages


def clock() -> datetime:
    return datetime.now(UTC)


def clear_site_cache(done: str, live: str = 'It is live on the site now.') -> None:
    """Clears the CDN after a change and says how it went."""
    flash_change(done, live, cache.try_purge(purge))


def flash_change(done: str, live: str, cache_error: str | None) -> None:
    if cache_error:
        flash(f'{done} {cache_error}', 'warning')
    else:
        flash(f'{done} {live}', 'success')


@bp.before_request
def protect_posts():
    if request.method == 'POST':
        auth.check_csrf()


@bp.context_processor
def inject_admin():
    return {
        'csrf_field': auth.CSRF_FIELD,
        'csrf_token': auth.csrf_token,
        'admin_name': session.get('admin_name'),
        'now': clock(),
        'publish_time': publish.format_publish_time,
        'preview_path': preview.path,
    }


@bp.errorhandler(400)
def bad_request(error):
    return render_template('admin/error.html', message=error.description), 400


@bp.errorhandler(413)
def too_large(_error):
    limit_mb = settings.MAX_UPLOAD_BYTES / 1_000_000
    message = (
        f'The upload is over {limit_mb:g} MB, which Vercel refuses. Save the '
        'article with fewer images, then add the rest through Edit.'
    )
    return render_template('admin/error.html', message=message), 413


@bp.route('/login', methods=['GET', 'POST'])
def login():
    if auth.signed_in():
        return redirect(url_for('admin.index'))

    error = None
    username = ''
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        user, error = auth.authenticate(
            users, username, request.form.get('password', '')
        )
        if user is not None:
            auth.sign_in(user)
            return redirect(url_for('admin.index'))

    status = 401 if error else 200
    return render_template('admin/login.html', error=error, username=username), status


@bp.route('/logout', methods=['POST'])
def logout():
    auth.sign_out()
    return redirect(url_for('admin.login'))


@bp.route('')
@auth.login_required
def index():
    return render_template('admin/articles.html', articles=articles.rows())


@bp.route('/cache/clear', methods=['POST'])
@auth.login_required
def clear_cache():
    """For changes made outside the admin, such as SQL or a script."""
    clear_site_cache('Cleared the site cache.')
    return redirect(url_for('admin.index'))


@bp.route('/articles/new', methods=['GET', 'POST'])
@auth.login_required
def new_article():
    if request.method == 'POST':
        return save_article(None)

    return render_form(None, {}, [])


@bp.route('/articles/<int:article_id>', methods=['GET', 'POST'])
@auth.login_required
def edit_article(article_id: int):
    existing = articles.get(article_id)
    if existing is None:
        abort(404)

    if request.method == 'POST':
        return save_article(existing)

    return render_form(existing, values_of(existing), [])


@bp.route('/articles/<int:article_id>/visibility', methods=['POST'])
@auth.login_required
def set_visibility(article_id: int):
    """
    Hides an article from the site, or shows it again. The form says which, so
    sending it twice leaves the article as asked rather than flipping it back.
    """
    existing = articles.get(article_id)
    if existing is None:
        abort(404)

    action = request.form.get('action')
    if action not in ('hide', 'show'):
        abort(400, 'Choose whether to hide or show the article.')

    articles.set_hidden(article_id, action == 'hide')
    if action == 'hide':
        clear_site_cache(f'Hid "{existing["title"]}".')
    else:
        clear_site_cache(
            f'"{existing["title"]}" is visible again.',
            live_message(existing['created_at'], clock()),
        )

    # Back to the page the button was on: the edit page or the list.
    if request.form.get('from') == 'edit':
        return redirect(url_for('admin.edit_article', article_id=article_id))
    return redirect(url_for('admin.index'))


@bp.route('/articles/<int:article_id>/delete', methods=['GET', 'POST'])
@auth.login_required
def delete_article(article_id: int):
    existing = articles.get(article_id)
    if existing is None:
        abort(404)

    if request.method == 'POST':
        articles.delete(article_id)
        clear_site_cache(f'Deleted "{existing["title"]}".')
        return redirect(url_for('admin.index'))

    return render_template('admin/delete.html', article=existing)


def values_of(article: dict) -> dict:
    return {
        'title': article['title'],
        'slug': article['slug'],
        'description': article['description'],
        'tags': ', '.join(article['tags']),
        'date': publish.form_datetime(article['created_at']),
    }


def render_form(existing: dict | None, values: dict, errors: list[str], status=200):
    missing = []
    if existing and existing['body_md']:
        missing = publish.referenced_images(existing['body_md'])

    return (
        render_template(
            'admin/form.html',
            article=existing,
            values=values,
            errors=errors,
            missing=missing,
            description_limit=publish.DESCRIPTION_LIMIT,
        ),
        status,
    )


def save_article(existing: dict | None):
    """Saves what the form sent. A typed value wins over the front matter."""
    form = request.form
    markdown_file = request.files.get('markdown')
    covers = publish.read_uploads(request.files.getlist('cover'))
    now = clock()
    result = saving.save_article(
        saving.Submission(
            markdown=(
                markdown_file.read()
                if markdown_file and markdown_file.filename
                else None
            ),
            images=publish.read_uploads(request.files.getlist('images')),
            cover=covers[0] if covers else None,
            slug=form.get('slug', ''),
            title=form.get('title', ''),
            description=form.get('description', ''),
            tags=form.get('tags', ''),
            date=form.get('date', ''),
        ),
        existing,
        articles=articles,
        uploader=uploader,
        purge=purge,
        now=now,
    )
    if result.errors:
        status = 502 if result.upload_failed else 400
        return render_form(existing, result.values, result.errors, status=status)

    for warning in result.warnings:
        flash(warning, 'warning')
    flash_change('Saved.', live_message(result.published, now), result.cache_error)
    return redirect(url_for('admin.edit_article', article_id=result.article_id))


def live_message(published: datetime, now: datetime) -> str:
    """What the success message says about when the article is on the site."""
    if published > now:
        return (
            f'Scheduled: it appears on the site on '
            f'{publish.format_publish_time(published)} (Brasília time).'
        )

    return 'It is live on the site now.'
