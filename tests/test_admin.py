import io
from datetime import UTC, datetime

import pytest
from conftest import BLOB_URL, NOW, FakeRepository
from PIL import Image
from psycopg.errors import UniqueViolation

import settings
import website.admin
import website.views
from website import auth, cache, create_app
from website.db import ARTICLE_WRITE_COLUMNS
from website.markdown import render

PASSWORD = 'correct horse battery staple'
PASSWORD_HASH = auth.hash_password(PASSWORD)
TOKEN = 'test-csrf-token'
CREATED = datetime(2026, 1, 5, 9, 30, tzinfo=UTC)

MARKDOWN = b"""---
titulo: "Axiomas da aritmetica"
descricao: "Os conjuntos numericos."
tags: [Matematica, Axiomas]
data: "2026-11-02"
status: pronto
---

## Introducao

Um texto com $x^2$.

![Figura](<imagens/Figura 1.png>)
"""


def png(size=(40, 20)) -> bytes:
    buffer = io.BytesIO()
    Image.new('RGB', size, 'white').save(buffer, 'PNG')
    return buffer.getvalue()


class FakeUsers:
    def __init__(self):
        self.user = {
            'id': 1,
            'username': 'joao',
            'password_hash': PASSWORD_HASH,
            'locked': False,
        }
        self.failures = 0

    def get(self, username):
        return dict(self.user) if username == self.user['username'] else None

    def record_failure(self, user_id, max_attempts, lock_minutes):
        self.failures += 1
        if self.failures >= max_attempts:
            self.user['locked'] = True
            self.failures = 0

    def record_success(self, user_id):
        self.failures = 0


class FakeArticles:
    def __init__(self, existing=()):
        self.by_id = {row['id']: dict(row) for row in existing}
        self.saved = []
        self.deleted = []
        self.visibility = []

    def rows(self):
        return list(self.by_id.values())

    def get(self, article_id):
        row = self.by_id.get(article_id)
        return dict(row) if row else None

    def get_by_slug(self, slug):
        for row in self.by_id.values():
            if row['slug'] == slug:
                return dict(row)

        return None

    def slug_taken(self, slug, exclude_id=None):
        return any(
            row['slug'] == slug and row['id'] != exclude_id
            for row in self.by_id.values()
        )

    def create(self, fields):
        assert set(fields) == set(ARTICLE_WRITE_COLUMNS)
        article_id = max(self.by_id, default=0) + 1
        self.by_id[article_id] = fields | {
            'id': article_id,
            'hidden': False,
            'updated_at': fields['created_at'],
        }
        self.saved.append(fields)
        return article_id

    def update(self, article_id, fields):
        assert set(fields) == set(ARTICLE_WRITE_COLUMNS)
        self.by_id[article_id] |= fields
        self.saved.append(fields)

    def set_hidden(self, article_id, hidden):
        self.visibility.append((article_id, hidden))
        self.by_id[article_id]['hidden'] = hidden

    def delete(self, article_id):
        self.deleted.append(article_id)
        del self.by_id[article_id]


class FakeUploader:
    def __init__(self):
        self.calls = []

    def __call__(self, pathname, data, content_type):
        self.calls.append((pathname, content_type))
        return f'{BLOB_URL}/{pathname}'


def stored_article(**overrides) -> dict:
    url = f'{BLOB_URL}/images/article/old/figura-1-0123456789ab.png'
    return {
        'id': 7,
        'slug': 'old',
        'title': 'Old title',
        'description': 'Old description',
        'tags': ['physics'],
        'image_url': f'{BLOB_URL}/images/article/old/cover-0123456789ab.png',
        'image_width': 1200,
        'image_height': 630,
        'body_md': f'## Old\n\n![Figura]({url}){{width=40 height=20}}\n\n![b](imagens/b.png)\n',
        'hidden': False,
        'created_at': CREATED,
        'updated_at': CREATED,
    } | overrides


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr(website.admin, 'clock', lambda: NOW)


@pytest.fixture(autouse=True)
def users(monkeypatch):
    fake = FakeUsers()
    monkeypatch.setattr(website.admin, 'users', fake)
    return fake


@pytest.fixture(autouse=True)
def articles(monkeypatch):
    fake = FakeArticles([stored_article()])
    monkeypatch.setattr(website.admin, 'articles', fake)
    return fake


@pytest.fixture(autouse=True)
def uploader(monkeypatch):
    fake = FakeUploader()
    monkeypatch.setattr(website.admin, 'uploader', fake)
    return fake


class FakePurge:
    def __init__(self):
        self.calls = 0
        self.error = None

    def __call__(self):
        self.calls += 1
        if self.error:
            raise self.error


@pytest.fixture(autouse=True)
def purge(monkeypatch):
    fake = FakePurge()
    monkeypatch.setattr(website.admin, 'purge', fake)
    return fake


@pytest.fixture
def app(monkeypatch, rows):
    monkeypatch.setattr(website.views, 'repository', FakeRepository(rows))
    return create_app()


@pytest.fixture
def anonymous(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session[auth.CSRF_FIELD] = TOKEN
    return client


@pytest.fixture
def admin(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session[auth.CSRF_FIELD] = TOKEN
        session['admin_id'] = 1
        session['admin_name'] = 'joao'
    return client


def form(**fields) -> dict:
    return {auth.CSRF_FIELD: TOKEN} | fields


def article_form(**fields) -> dict:
    files = {
        'markdown': (io.BytesIO(MARKDOWN), 'artigo.md'),
        'images': [(io.BytesIO(png()), 'Figura 1.png')],
    }
    return form(**(files | fields))


def flashes(client) -> list[tuple[str, str]]:
    with client.session_transaction() as session:
        return session.get('_flashes', [])


# Caching and headers


def assert_private(response):
    assert response.headers['Cache-Control'] == 'private, no-store'
    assert response.headers['X-Robots-Tag'] == 'noindex'
    assert response.headers['X-Frame-Options'] == 'DENY'
    assert 'Vercel-CDN-Cache-Control' not in response.headers
    assert 'ETag' not in response.headers


@pytest.mark.parametrize(
    'path', ['/admin/login', '/admin', '/admin/articles/new', '/admin/nothing']
)
def test_admin_responses_are_never_cached_when_signed_out(anonymous, path):
    assert_private(anonymous.get(path))


@pytest.mark.parametrize(
    'path',
    ['/admin', '/admin/articles/new', '/admin/articles/7', '/admin/articles/7/delete'],
)
def test_admin_pages_are_never_cached_when_signed_in(admin, path):
    response = admin.get(path)

    assert response.status_code == 200
    assert_private(response)


def test_admin_posts_are_never_cached(admin):
    assert_private(admin.post('/admin/articles/new', data=form()))


def test_public_pages_stay_public_and_set_no_cookie(anonymous):
    response = anonymous.get('/articles')

    assert response.headers['Cache-Control'].startswith('public')
    assert 'Vercel-CDN-Cache-Control' in response.headers
    assert 'Set-Cookie' not in response.headers


def test_a_path_that_only_starts_like_admin_is_public(anonymous):
    response = anonymous.get('/administrator')

    assert response.status_code == 404
    assert response.headers.get('X-Robots-Tag') is None


# Signing in


@pytest.mark.parametrize(
    'path',
    ['/admin', '/admin/articles/new', '/admin/articles/7', '/admin/articles/7/delete'],
)
def test_every_page_redirects_to_login_when_signed_out(anonymous, path):
    response = anonymous.get(path)

    assert response.status_code == 302
    assert response.headers['Location'] == '/admin/login'


@pytest.mark.parametrize(
    'path',
    [
        '/admin/articles/new',
        '/admin/articles/7',
        '/admin/articles/7/delete',
        '/admin/articles/7/visibility',
    ],
)
def test_posts_redirect_to_login_when_signed_out(anonymous, articles, path):
    response = anonymous.post(path, data=form(action='hide'))

    assert response.headers['Location'] == '/admin/login'
    assert articles.saved == [] and articles.deleted == []
    assert articles.visibility == []


def test_right_password_signs_in(anonymous):
    response = anonymous.post(
        '/admin/login', data=form(username='joao', password=PASSWORD)
    )

    assert response.headers['Location'] == '/admin'
    with anonymous.session_transaction() as session:
        assert session['admin_id'] == 1
        assert session.permanent


def test_signing_in_starts_a_fresh_session(anonymous):
    with anonymous.session_transaction() as session:
        session['planted'] = 'value'

    anonymous.post('/admin/login', data=form(username='joao', password=PASSWORD))

    with anonymous.session_transaction() as session:
        assert 'planted' not in session


def test_session_cookie_flags(anonymous):
    anonymous.post('/admin/login', data=form(username='joao', password=PASSWORD))

    cookie = anonymous.get_cookie('session')
    assert cookie.http_only
    assert cookie.same_site == 'Lax'


def test_session_cookie_is_secure_on_vercel(monkeypatch):
    monkeypatch.setattr(settings, 'ON_VERCEL', True)
    monkeypatch.setattr(settings, 'SECRET_KEY', 'x' * 64)

    assert create_app().config['SESSION_COOKIE_SECURE'] is True


def test_session_lasts_eight_hours(app):
    assert app.config['PERMANENT_SESSION_LIFETIME'].total_seconds() == 8 * 3600


@pytest.mark.parametrize(
    ('username', 'password'), [('joao', 'wrong password'), ('nobody', PASSWORD)]
)
def test_wrong_credentials_get_the_same_answer(anonymous, username, password):
    response = anonymous.post(
        '/admin/login', data=form(username=username, password=password)
    )

    assert response.status_code == 401
    assert auth.WRONG_CREDENTIALS in response.text
    with anonymous.session_transaction() as session:
        assert 'admin_id' not in session


def test_wrong_passwords_lock_the_account(anonymous):
    for _ in range(settings.ADMIN_MAX_ATTEMPTS):
        anonymous.post('/admin/login', data=form(username='joao', password='nope'))

    response = anonymous.post(
        '/admin/login', data=form(username='joao', password=PASSWORD)
    )

    assert response.status_code == 401
    assert 'Too many wrong attempts' in response.text
    with anonymous.session_transaction() as session:
        assert 'admin_id' not in session


def test_a_right_password_resets_the_count(anonymous, users):
    anonymous.post('/admin/login', data=form(username='joao', password='nope'))
    anonymous.post('/admin/login', data=form(username='joao', password=PASSWORD))

    assert users.failures == 0


def test_signing_out_clears_the_session(admin):
    response = admin.post('/admin/logout', data=form())

    assert response.headers['Location'] == '/admin/login'
    with admin.session_transaction() as session:
        assert 'admin_id' not in session
    assert admin.get('/admin').status_code == 302


def test_login_page_sends_a_signed_in_admin_on(admin):
    assert admin.get('/admin/login').headers['Location'] == '/admin'


def test_secret_key_is_required_on_vercel(monkeypatch):
    monkeypatch.setattr(settings, 'ON_VERCEL', True)
    monkeypatch.setattr(settings, 'SECRET_KEY', None)

    with pytest.raises(RuntimeError, match='SECRET_KEY'):
        create_app()


# CSRF


@pytest.mark.parametrize('token', [None, '', 'wrong-token'])
@pytest.mark.parametrize(
    'path',
    [
        '/admin/login',
        '/admin/logout',
        '/admin/articles/new',
        '/admin/articles/7',
        '/admin/articles/7/delete',
        '/admin/articles/7/visibility',
    ],
)
def test_posts_without_the_right_csrf_token_are_refused(admin, articles, path, token):
    data = {'action': 'hide'} if token is None else {auth.CSRF_FIELD: token}

    response = admin.post(path, data=data)

    assert response.status_code == 400
    assert 'did not come from this site' in response.text
    assert articles.saved == [] and articles.deleted == []
    assert articles.visibility == []
    assert 7 in articles.by_id


def test_csrf_is_refused_when_the_session_has_no_token(app):
    client = app.test_client()

    response = client.post(
        '/admin/login',
        data={auth.CSRF_FIELD: '', 'username': 'joao', 'password': PASSWORD},
    )

    assert response.status_code == 400


def test_forms_carry_the_sessions_token(admin):
    assert f'value="{TOKEN}"' in admin.get('/admin/articles/new').text


# Listing and deleting


def test_list_shows_articles_with_their_links(admin):
    page = admin.get('/admin').text

    assert 'Old title' in page
    assert 'href="/admin/articles/7"' in page
    assert 'href="/articles/old"' in page


def test_delete_asks_first(admin, articles):
    page = admin.get('/admin/articles/7/delete').text

    assert 'Delete "Old title"?' in page
    assert articles.deleted == []


def test_delete(admin, articles):
    response = admin.post('/admin/articles/7/delete', data=form())

    assert response.headers['Location'] == '/admin'
    assert articles.deleted == [7]


@pytest.mark.parametrize('path', ['/admin/articles/99', '/admin/articles/99/delete'])
def test_unknown_article_is_404(admin, path):
    assert admin.get(path).status_code == 404


# Hiding


def test_hide_from_the_list(admin, articles, purge):
    response = admin.post('/admin/articles/7/visibility', data=form(action='hide'))

    assert response.headers['Location'] == '/admin'
    assert articles.visibility == [(7, True)]
    assert purge.calls == 1
    assert 'Hid &#34;Old title&#34;.' in admin.get('/admin').text


def test_show_again_from_the_edit_page(admin, articles, purge):
    articles.by_id[7]['hidden'] = True

    response = admin.post(
        '/admin/articles/7/visibility', data=form(action='show', **{'from': 'edit'})
    )

    assert response.headers['Location'] == '/admin/articles/7'
    assert articles.visibility == [(7, False)]
    assert purge.calls == 1


def test_hiding_twice_keeps_it_hidden(admin, articles):
    admin.post('/admin/articles/7/visibility', data=form(action='hide'))
    admin.post('/admin/articles/7/visibility', data=form(action='hide'))

    assert articles.visibility == [(7, True), (7, True)]
    assert articles.by_id[7]['hidden'] is True


@pytest.mark.parametrize('action', [None, '', 'toggle'])
def test_visibility_needs_hide_or_show(admin, articles, purge, action):
    data = form() if action is None else form(action=action)

    response = admin.post('/admin/articles/7/visibility', data=data)

    assert response.status_code == 400
    assert articles.visibility == []
    assert purge.calls == 0


def test_visibility_of_an_unknown_article_is_404(admin, articles):
    response = admin.post('/admin/articles/99/visibility', data=form(action='hide'))

    assert response.status_code == 404
    assert articles.visibility == []


def test_visibility_is_post_only(admin, articles):
    assert admin.get('/admin/articles/7/visibility').status_code in (404, 405)
    assert articles.visibility == []


def test_list_marks_hidden_articles_and_offers_to_show_them(admin, articles):
    articles.by_id[7]['hidden'] = True

    page = admin.get('/admin').text

    assert '<span class="badge">Hidden</span>' in page
    assert 'value="show"' in page and 'value="hide"' not in page
    assert '/articles/old"' not in page


def test_list_offers_to_hide_visible_articles(admin):
    page = admin.get('/admin').text

    assert 'badge' not in page
    assert 'value="hide"' in page
    assert '/articles/old"' in page


def test_edit_page_says_the_article_is_hidden(admin, articles):
    articles.by_id[7]['hidden'] = True

    page = admin.get('/admin/articles/7').text

    assert "isn't on the site" in page
    assert 'value="show"' in page
    assert 'View on the site' not in page


def test_delete_page_offers_hiding_instead(admin, articles):
    assert 'value="hide"' in admin.get('/admin/articles/7/delete').text

    articles.by_id[7]['hidden'] = True
    assert 'value="hide"' not in admin.get('/admin/articles/7/delete').text


def test_saving_leaves_visibility_alone(admin, articles):
    articles.by_id[7]['hidden'] = True

    admin.post('/admin/articles/7', data=article_form())

    assert articles.saved
    assert 'hidden' not in articles.saved[-1]
    assert articles.by_id[7]['hidden'] is True
    assert articles.visibility == []


# Publishing


def test_publish_from_markdown_and_images(admin, articles, uploader):
    response = admin.post('/admin/articles/new', data=article_form())

    assert response.status_code == 302
    row = articles.saved[-1]
    assert row['title'] == 'Axiomas da aritmetica'
    assert row['slug'] == 'axiomas-da-aritmetica'
    assert row['description'] == 'Os conjuntos numericos.'
    assert row['tags'] == ['matematica', 'axiomas']
    assert row['created_at'] == datetime(2026, 11, 2, 12, tzinfo=UTC)
    assert row['has_math'] is True

    pathname, content_type = uploader.calls[0]
    assert pathname.startswith('images/article/axiomas-da-aritmetica/figura-1-')
    assert content_type == 'image/png'
    assert f'![Figura]({BLOB_URL}/{pathname}){{width=40 height=20}}' in row['body_md']

    article_id = max(articles.by_id)
    assert response.headers['Location'] == f'/admin/articles/{article_id}'
    assert ('success', 'Saved. It is live on the site now.') in flashes(admin)


def test_saving_stores_the_whole_render(admin, articles):
    admin.post('/admin/articles/new', data=article_form())

    row = articles.saved[-1]
    result = render(row['body_md'])
    assert row['body_text'] == result.text
    assert row['body_html'] == result.html
    assert row['toc'] == result.toc
    assert row['word_count'] == result.word_count
    assert 'search' not in row
    assert 'content' not in row


def test_form_values_win_over_the_front_matter(admin, articles):
    admin.post(
        '/admin/articles/new',
        data=article_form(
            title='Typed title',
            slug='typed-slug',
            description='Typed',
            tags='Physics, PHYSICS, Math',
            date='2026-12-01',
        ),
    )

    row = articles.saved[-1]
    assert row['title'] == 'Typed title'
    assert row['slug'] == 'typed-slug'
    assert row['description'] == 'Typed'
    assert row['tags'] == ['physics', 'math']
    assert row['created_at'] == datetime(2026, 12, 1, 12, tzinfo=UTC)


def test_cover_image(admin, articles):
    data = article_form()
    data['cover'] = (io.BytesIO(png((1200, 630))), 'capa.png')

    admin.post('/admin/articles/new', data=data)

    row = articles.saved[-1]
    assert row['image_url'].startswith(
        f'{BLOB_URL}/images/article/axiomas-da-aritmetica/capa-'
    )
    assert (row['image_width'], row['image_height']) == (1200, 630)


def test_missing_images_and_a_draft_status_are_warnings(admin, articles):
    draft = MARKDOWN.replace(b'status: pronto', b'status: rascunho')

    response = admin.post(
        '/admin/articles/new',
        data=form(markdown=(io.BytesIO(draft), 'artigo.md')),
    )

    assert response.status_code == 302
    assert '![Figura](<imagens/Figura 1.png>)' in articles.saved[-1]['body_md']
    messages = [
        message for category, message in flashes(admin) if category == 'warning'
    ]
    assert any('imagens/Figura 1.png' in message for message in messages)
    assert any('status: rascunho' in message for message in messages)


def test_an_edit_without_a_file_keeps_the_series_of_the_stored_text(admin, articles):
    articles.by_id[7]['body_md'] = (
        '---\nserie: fisica-basica\nordem: 3\n---\n\n## Old\n'
    )

    response = admin.post('/admin/articles/7', data=form(title='Renamed'))

    assert response.status_code == 302
    row = articles.saved[-1]
    assert (row['series'], row['series_order']) == ('fisica-basica', 3)


def test_an_edit_without_a_file_keeps_the_video_of_the_stored_text(admin, articles):
    articles.by_id[7]['body_md'] = (
        '---\nvideo: https://www.youtube.com/shorts/dQw4w9WgXcQ\n---\n\n## Old\n'
    )

    response = admin.post('/admin/articles/7', data=form(title='Renamed'))

    assert response.status_code == 302
    assert (
        articles.saved[-1]['video_url'] == 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'
    )


def test_a_long_description_is_a_warning(admin, articles):
    admin.post('/admin/articles/new', data=article_form(description='x' * 200))

    assert articles.saved
    assert any('200 characters' in message for _, message in flashes(admin))


def test_markdown_is_required_for_a_new_article(admin, articles):
    response = admin.post('/admin/articles/new', data=form(title='No file'))

    assert response.status_code == 400
    assert 'Choose the article&#39;s .md file.' in response.text
    assert articles.saved == []


def test_a_file_that_is_not_an_image_stops_the_save(admin, articles, uploader):
    data = article_form()
    data['images'] = [
        (io.BytesIO(png()), 'Figura 1.png'),
        (io.BytesIO(b'<svg/>'), 'x.png'),
    ]

    response = admin.post('/admin/articles/new', data=data)

    assert response.status_code == 400
    assert 'x.png is not a PNG, JPEG, WebP, GIF or SVG image' in response.text
    assert uploader.calls == []
    assert articles.saved == []


SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 360">'
    b'<rect width="640" height="360"/></svg>'
)


def test_an_svg_in_the_text_is_uploaded_as_svg(admin, articles, uploader):
    svg_markdown = MARKDOWN.replace(b'imagens/Figura 1.png', b'imagens/conjuntos.svg')
    data = form(markdown=(io.BytesIO(svg_markdown), 'artigo.md'))
    data['images'] = [(io.BytesIO(SVG), 'conjuntos.svg')]

    response = admin.post('/admin/articles/new', data=data)

    assert response.status_code == 302
    pathname, content_type = uploader.calls[0]
    assert pathname.startswith('images/article/axiomas-da-aritmetica/conjuntos-')
    assert pathname.endswith('.svg')
    assert content_type == 'image/svg+xml'
    assert (
        f'({BLOB_URL}/{pathname}){{width=640 height=360}}'
        in (articles.saved[-1]['body_md'])
    )


def test_an_svg_cover_stops_the_save(admin, articles, uploader):
    data = article_form()
    data['cover'] = (io.BytesIO(SVG), 'capa.svg')

    response = admin.post('/admin/articles/new', data=data)

    assert response.status_code == 400
    assert 'capa.svg is an SVG; the cover has to be PNG' in response.text
    assert uploader.calls == []
    assert articles.saved == []


def test_a_slug_in_use_stops_the_save(admin, articles, uploader):
    response = admin.post('/admin/articles/new', data=article_form(slug='old'))

    assert response.status_code == 400
    assert 'already uses the slug &#34;old&#34;' in response.text
    assert uploader.calls == []
    assert articles.saved == []


def test_a_slug_race_is_caught(admin, articles, monkeypatch):
    def collide(_fields):
        raise UniqueViolation()

    monkeypatch.setattr(articles, 'create', collide)

    response = admin.post('/admin/articles/new', data=article_form())

    assert response.status_code == 400
    assert 'already uses the slug' in response.text


def test_bad_slug_and_empty_body(admin):
    response = admin.post(
        '/admin/articles/new',
        data=form(
            markdown=(io.BytesIO(b'---\ntitulo: X\n---\n\n'), 'artigo.md'),
            slug='Not A Slug',
        ),
    )

    assert response.status_code == 400
    assert 'lowercase letters, digits and dashes' in response.text
    assert 'no text after the front matter' in response.text


def test_markdown_must_be_utf8(admin):
    response = admin.post(
        '/admin/articles/new',
        data=form(markdown=(io.BytesIO('título'.encode('latin-1')), 'a.md'), title='T'),
    )

    assert response.status_code == 400
    assert 'not UTF-8' in response.text


def test_failed_upload_saves_nothing(admin, articles, monkeypatch):
    def broken(*_args):
        raise ConnectionError('Blob is down')

    monkeypatch.setattr(website.admin, 'uploader', broken)

    response = admin.post('/admin/articles/new', data=article_form())

    assert response.status_code == 502
    assert 'Vercel Blob failed' in response.text
    assert articles.saved == []


def test_too_large_an_upload_gets_a_clear_answer(app, admin):
    app.config['MAX_CONTENT_LENGTH'] = 1000

    response = admin.post(
        '/admin/articles/new',
        data=form(markdown=(io.BytesIO(b'x' * 5000), 'artigo.md')),
    )

    assert response.status_code == 413
    assert 'add the rest through Edit' in response.text
    assert_private(response)


# Editing


def test_edit_form_is_prefilled(admin):
    page = admin.get('/admin/articles/7').text

    assert 'value="Old title"' in page
    assert 'value="old"' in page
    assert 'value="physics"' in page
    # 09:30 UTC is 06:30 in Brasília.
    assert 'value="2026-01-05T06:30"' in page
    assert 'Still without an image: imagens/b.png' in page


def test_edit_without_a_new_file_keeps_the_text_and_adds_images(
    admin, articles, uploader
):
    response = admin.post(
        '/admin/articles/7',
        data=form(
            title='Old title',
            slug='old',
            description='Old description',
            tags='physics',
            date='2026-01-05',
            images=[(io.BytesIO(png((10, 10))), 'b.png')],
        ),
    )

    assert response.headers['Location'] == '/admin/articles/7'
    row = articles.saved[-1]
    pathname = uploader.calls[0][0]
    assert f'![b]({BLOB_URL}/{pathname}){{width=10 height=10}}' in row['body_md']
    assert 'figura-1-0123456789ab.png){width=40 height=20}' in row['body_md']
    # Same date: the exact time stays, and with it the order of the list.
    assert row['created_at'] == CREATED
    # No new cover: the old one stays.
    assert row['image_url'] == stored_article()['image_url']
    assert (row['image_width'], row['image_height']) == (1200, 630)


def test_a_new_file_reuses_images_uploaded_before(admin, articles, uploader):
    admin.post(
        '/admin/articles/7',
        data=form(
            markdown=(io.BytesIO(MARKDOWN), 'artigo.md'),
            title='Old title',
            slug='old',
            date='2026-01-05',
        ),
    )

    row = articles.saved[-1]
    assert uploader.calls == []
    assert (
        f'![Figura]({BLOB_URL}/images/article/old/figura-1-0123456789ab.png)'
        '{width=40 height=20}' in row['body_md']
    )
    assert '## Introducao' in row['body_md']


def test_changing_the_date_moves_the_article(admin, articles):
    admin.post(
        '/admin/articles/7',
        data=form(title='Old title', slug='old', date='2025-06-30'),
    )

    assert articles.saved[-1]['created_at'] == datetime(2025, 6, 30, 12, tzinfo=UTC)


def markdown_dated(data: str) -> tuple:
    text = MARKDOWN.replace(b'data: "2026-11-02"', f'data: {data}'.encode())
    return (io.BytesIO(text), 'artigo.md')


def publish_new(admin, **fields):
    return admin.post('/admin/articles/new', data=article_form(**fields))


def test_no_date_anywhere_publishes_now(admin, articles):
    publish_new(admin, markdown=markdown_dated('""'))

    assert articles.saved[-1]['created_at'] == NOW


def test_a_typed_date_and_time_is_brasilia(admin, articles):
    publish_new(admin, date='2026-12-20T18:00')

    assert articles.saved[-1]['created_at'] == datetime(2026, 12, 20, 21, tzinfo=UTC)


def test_front_matter_may_give_a_time(admin, articles):
    publish_new(admin, markdown=markdown_dated('"2026-12-20 18:00"'))

    assert articles.saved[-1]['created_at'] == datetime(2026, 12, 20, 21, tzinfo=UTC)


def test_a_future_day_alone_goes_out_at_nine_in_brasilia(admin, articles):
    publish_new(admin, markdown=markdown_dated('2026-12-20'))

    assert articles.saved[-1]['created_at'] == datetime(2026, 12, 20, 12, tzinfo=UTC)


def test_today_alone_before_nine_publishes_at_once(admin, articles, monkeypatch):
    early = datetime(2026, 12, 6, 10, tzinfo=UTC)  # 07:00 in Brasília
    monkeypatch.setattr(website.admin, 'clock', lambda: early)

    publish_new(admin, markdown=markdown_dated('2026-12-06'))

    assert articles.saved[-1]['created_at'] == early


def test_a_date_that_is_not_one_is_refused(admin, articles):
    response = publish_new(admin, date='2026-12-20 at six')

    assert response.status_code == 400
    assert '&#34;2026-12-20 at six&#34; is not a date and time.' in response.text
    assert 'value="2026-12-20 at six"' in response.text
    assert articles.saved == []


def test_resaving_the_same_minute_keeps_the_exact_time(admin, articles):
    exact = datetime(2026, 12, 20, 21, 0, 41, tzinfo=UTC)
    articles.by_id[7]['created_at'] = exact

    admin.post(
        '/admin/articles/7',
        data=form(title='Old title', slug='old', date='2026-12-20T18:00'),
    )

    assert articles.saved[-1]['created_at'] == exact


def test_an_empty_date_keeps_the_article_s(admin, articles):
    admin.post('/admin/articles/7', data=form(title='Old title', slug='old', date=''))

    assert articles.saved[-1]['created_at'] == CREATED


def test_an_article_may_keep_its_own_slug(admin):
    response = admin.post('/admin/articles/7', data=form(title='Old title', slug='old'))

    assert response.status_code == 302


def test_editing_an_article_without_markdown_needs_a_file(admin, articles):
    articles.by_id[7]['body_md'] = None

    response = admin.post('/admin/articles/7', data=form(title='Old title', slug='old'))

    assert response.status_code == 400
    assert '.md file' in response.text


# Clearing the CDN cache


def test_saving_clears_the_site_cache(admin, purge):
    admin.post('/admin/articles/new', data=article_form())

    assert purge.calls == 1


def test_deleting_clears_the_site_cache(admin, purge):
    admin.post('/admin/articles/7/delete', data=form())

    assert purge.calls == 1
    assert ('success', 'Deleted "Old title". It is live on the site now.') in flashes(
        admin
    )


def test_a_failed_purge_keeps_the_save_and_says_so(admin, articles, purge):
    purge.error = cache.PurgeError('Vercel answered 403 for production')

    response = admin.post('/admin/articles/new', data=article_form())

    assert response.status_code == 302
    assert articles.saved
    [(category, message)] = flashes(admin)
    assert category == 'warning'
    assert 'Saved.' in message
    assert 'Vercel answered 403' in message
    assert 'within 5 minutes' in message


def test_rejected_forms_do_not_clear_the_cache(admin, purge):
    admin.post('/admin/articles/new', data=form(title='No file'))

    assert purge.calls == 0


def test_the_cache_can_be_cleared_by_hand(admin, purge):
    response = admin.post('/admin/cache/clear', data=form())

    assert response.headers['Location'] == '/admin'
    assert purge.calls == 1


def test_clearing_by_hand_needs_sign_in_and_csrf(anonymous, admin, purge):
    assert anonymous.post('/admin/cache/clear', data=form()).status_code == 302
    assert admin.post('/admin/cache/clear', data={}).status_code == 400
    assert purge.calls == 0


# Scheduling

# 18:00 on 20 December in Brasília, after the fixed clock.
LATER = datetime(2026, 12, 20, 21, tzinfo=UTC)


def test_list_says_when_a_scheduled_article_goes_live(admin, articles):
    articles.by_id[7]['created_at'] = LATER

    page = admin.get('/admin').text

    assert 'Scheduled · 20 Dec 2026 at 18:00' in page
    assert '/articles/old"' not in page


def test_list_marks_a_scheduled_article_that_is_also_hidden(admin, articles):
    articles.by_id[7] |= {'created_at': LATER, 'hidden': True}

    page = admin.get('/admin').text

    assert '<span class="badge">Hidden</span>' in page
    assert 'Scheduled · 20 Dec 2026 at 18:00' in page


def test_edit_page_says_when_a_scheduled_article_goes_live(admin, articles):
    articles.by_id[7]['created_at'] = LATER

    page = admin.get('/admin/articles/7').text

    assert 'appears on the site on 20 Dec 2026 at 18:00 (Brasília time)' in page
    assert 'View on the site' not in page
    assert 'value="2026-12-20T18:00"' in page


def test_a_published_article_has_no_schedule_notice(admin):
    page = admin.get('/admin/articles/7').text

    assert 'Scheduled' not in page
    assert 'View on the site' in page


def test_saving_a_scheduled_article_says_when_it_goes_live(admin, articles):
    admin.post('/admin/articles/new', data=article_form(date='2026-12-20T18:00'))

    assert articles.saved[-1]['created_at'] == LATER

    assert (
        'success',
        'Saved. Scheduled: it appears on the site on 20 Dec 2026 at 18:00 '
        '(Brasília time).',
    ) in flashes(admin)


def test_showing_a_scheduled_article_says_when_it_goes_live(admin, articles):
    articles.by_id[7] |= {'created_at': LATER, 'hidden': True}

    admin.post('/admin/articles/7/visibility', data=form(action='show'))

    assert (
        'success',
        '"Old title" is visible again. Scheduled: it appears on the site on '
        '20 Dec 2026 at 18:00 (Brasília time).',
    ) in flashes(admin)


@pytest.mark.parametrize('path', ['/admin/login', '/admin', '/admin/articles/7'])
def test_admin_never_loads_web_analytics(monkeypatch, anonymous, admin, path):
    monkeypatch.setattr(settings, 'ON_VERCEL', True)
    client = anonymous if path == '/admin/login' else admin

    assert '/_vercel/insights' not in client.get(path).text


def test_list_links_a_scheduled_article_to_its_preview(admin, articles):
    articles.by_id[7]['created_at'] = LATER

    page = admin.get('/admin').text

    assert '/articles/old?preview=' in page
    assert '>Preview</a>' in page


@pytest.mark.parametrize(
    'change', [{'created_at': LATER, 'hidden': True}, {'hidden': False}]
)
def test_list_has_no_preview_for_hidden_or_published_articles(admin, articles, change):
    articles.by_id[7] |= change

    assert '?preview=' not in admin.get('/admin').text
