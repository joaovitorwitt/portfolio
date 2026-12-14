import io

import pytest
from conftest import BLOB_URL, NOW, SITE_URL, FakeRepository
from test_admin import (
    CREATED,
    MARKDOWN,
    SVG,
    FakeArticles,
    FakePurge,
    FakeUploader,
    png,
    stored_article,
)

import settings
import website.admin
import website.api
import website.views
from scripts import create_publish_token
from website import auth, cache, create_app, preview

TOKEN = 'a-publish-token'
AUTH = {'Authorization': f'Bearer {TOKEN}'}
NEW = 'axiomas'


@pytest.fixture(autouse=True)
def token_hash(monkeypatch):
    monkeypatch.setattr(settings, 'PUBLISH_TOKEN_HASH', auth.hash_token(TOKEN))


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr(website.api, 'clock', lambda: NOW)


@pytest.fixture(autouse=True)
def articles(monkeypatch):
    fake = FakeArticles([stored_article()])
    monkeypatch.setattr(website.api, 'articles', fake)
    return fake


@pytest.fixture(autouse=True)
def uploader(monkeypatch):
    fake = FakeUploader()
    monkeypatch.setattr(website.api, 'uploader', fake)
    return fake


@pytest.fixture(autouse=True)
def purge(monkeypatch):
    fake = FakePurge()
    monkeypatch.setattr(website.api, 'purge', fake)
    return fake


@pytest.fixture
def app(monkeypatch, rows):
    monkeypatch.setattr(website.views, 'repository', FakeRepository(rows))
    return create_app()


@pytest.fixture
def post(app):
    client = app.test_client()

    def send(headers=AUTH, **fields):
        return client.post('/api/articles', data=package(**fields), headers=headers)

    return send


def package(**fields) -> dict:
    """What the Action sends. A field given as None is left out."""
    data = {
        'slug': NEW,
        'markdown': (io.BytesIO(MARKDOWN), 'artigo.md'),
        'images[]': [(io.BytesIO(png()), 'Figura 1.png')],
        'cover': (io.BytesIO(png((1200, 630))), 'capa.png'),
    } | fields
    return {name: value for name, value in data.items() if value is not None}


def assert_nothing_happened(articles, uploader, purge):
    assert articles.saved == []
    assert uploader.calls == []
    assert purge.calls == 0


# The token


@pytest.mark.parametrize(
    'headers',
    [
        {},
        {'Authorization': ''},
        {'Authorization': 'Bearer'},
        {'Authorization': 'Bearer '},
        {'Authorization': 'Bearer wrong'},
        {'Authorization': 'Bearer não-é-ascii'},
        {'Authorization': TOKEN},
        {'Authorization': f'Basic {TOKEN}'},
        # The hash is not the token.
        {'Authorization': f'Bearer {auth.hash_token(TOKEN)}'},
    ],
)
def test_a_bad_token_is_refused(post, articles, uploader, purge, headers):
    response = post(headers=headers)

    assert response.status_code == 401
    assert response.json['errors']
    assert_nothing_happened(articles, uploader, purge)


def test_every_token_is_refused_when_no_hash_is_set(post, articles, monkeypatch):
    monkeypatch.setattr(settings, 'PUBLISH_TOKEN_HASH', '')

    assert post().status_code == 401
    assert post(headers={'Authorization': 'Bearer '}).status_code == 401
    assert articles.saved == []


def test_an_admin_session_is_not_enough(app, articles):
    client = app.test_client()
    with client.session_transaction() as session:
        session['admin_id'] = 1

    assert client.post('/api/articles', data=package()).status_code == 401
    assert articles.saved == []


def test_the_script_prints_a_token_that_matches_its_hash(capsys, monkeypatch):
    create_publish_token.main()

    _, token, _, token_hash = capsys.readouterr().out.splitlines()
    monkeypatch.setattr(settings, 'PUBLISH_TOKEN_HASH', token_hash.strip())
    assert auth.valid_publish_token(f'Bearer {token.strip()}')


# Creating


def test_a_new_slug_creates_the_article(post, articles, uploader, purge):
    response = post()

    assert response.status_code == 201
    assert response.json == {
        'id': 8,
        'slug': NEW,
        'url': f'{SITE_URL}/articles/{NEW}',
        'created': True,
        'warnings': [],
    }
    assert response.headers['Cache-Control'] == 'no-store'
    assert 'Set-Cookie' not in response.headers
    row = articles.by_id[8]
    assert row['title'] == 'Axiomas da aritmetica'
    assert row['image_url'].startswith(f'{BLOB_URL}/images/article/{NEW}/capa-')
    assert (row['image_width'], row['image_height']) == (1200, 630)
    assert f'({BLOB_URL}/images/article/{NEW}/figura-1-' in row['body_md']
    assert len(uploader.calls) == 2
    assert purge.calls == 1


def test_it_stores_the_same_row_as_the_admin_form(app, post, articles, monkeypatch):
    in_admin = FakeArticles([stored_article()])
    monkeypatch.setattr(website.admin, 'articles', in_admin)
    monkeypatch.setattr(website.admin, 'uploader', FakeUploader())
    monkeypatch.setattr(website.admin, 'purge', FakePurge())
    monkeypatch.setattr(website.admin, 'clock', lambda: NOW)
    client = app.test_client()
    with client.session_transaction() as session:
        session[auth.CSRF_FIELD] = 'csrf'
        session['admin_id'] = 1

    data = package()
    data['images'] = data.pop('images[]')
    client.post('/admin/articles/new', data=data | {auth.CSRF_FIELD: 'csrf'})
    post()

    assert in_admin.saved == articles.saved != []


def test_a_future_date_schedules_the_article(post, articles):
    future = MARKDOWN.replace(b'2026-11-02', b'2026-12-20')

    response = post(markdown=(io.BytesIO(future), 'artigo.md'))

    assert response.status_code == 201
    assert articles.saved[-1]['created_at'] > NOW


# Updating


def test_the_same_slug_updates_the_article(post, articles, uploader):
    first = post().json
    uploads = len(uploader.calls)
    edited = MARKDOWN.replace(b'Um texto', b'Outro texto')

    response = post(markdown=(io.BytesIO(edited), 'artigo.md'))

    assert response.status_code == 200
    assert response.json == first | {'created': False}
    assert len(articles.by_id) == 2
    assert 'Outro texto' in articles.by_id[8]['body_md']
    assert articles.saved[0]['created_at'] == articles.saved[1]['created_at']
    # The figure and the cover are the same files.
    assert len(uploader.calls) == uploads


def test_only_the_image_that_changed_is_uploaded(post, articles, uploader):
    post()
    before = articles.by_id[8]['image_url']
    uploader.calls.clear()

    post(**{'images[]': [(io.BytesIO(png((80, 20))), 'Figura 1.png')]})

    [(pathname, _)] = uploader.calls
    assert pathname.startswith(f'images/article/{NEW}/figura-1-')
    body = articles.by_id[8]['body_md']
    assert f'({BLOB_URL}/{pathname}){{width=80 height=20}}' in body
    assert articles.by_id[8]['image_url'] == before


def test_an_unchanged_image_with_its_own_attributes_is_not_uploaded_again(
    post, uploader
):
    markdown = MARKDOWN.replace(b'1.png>)', b'1.png>){.wide}')
    post(markdown=(io.BytesIO(markdown), 'artigo.md'))
    uploader.calls.clear()

    post(markdown=(io.BytesIO(markdown), 'artigo.md'))

    assert uploader.calls == []


def test_an_update_without_a_cover_keeps_the_old_one(post, articles):
    post(slug='old', cover=None)

    assert articles.by_id[7]['image_url'] == stored_article()['image_url']
    assert articles.by_id[7]['created_at'] != CREATED


def test_a_hidden_article_stays_hidden_and_says_so(post, articles):
    articles.by_id[7]['hidden'] = True

    response = post(slug='old')

    assert response.status_code == 200
    assert articles.by_id[7]['hidden'] is True
    assert any('hidden' in warning for warning in response.json['warnings'])


# Series


SERIES_MARKDOWN = MARKDOWN.replace(
    b'status: pronto', b'serie: matematica-basica\nordem: 2\nstatus: pronto'
)


def test_the_series_and_its_order_are_stored(post, articles):
    response = post(markdown=(io.BytesIO(SERIES_MARKDOWN), 'artigo.md'))

    assert response.status_code == 201
    assert response.json['warnings'] == []
    row = articles.by_id[8]
    assert (row['series'], row['series_order']) == ('matematica-basica', 2)


def test_front_matter_without_a_series_clears_it(post, articles):
    post(markdown=(io.BytesIO(SERIES_MARKDOWN), 'artigo.md'))

    post()

    assert (articles.by_id[8]['series'], articles.by_id[8]['series_order']) == (
        None,
        None,
    )


def test_an_unknown_series_is_stored_with_a_warning(post, articles):
    markdown = SERIES_MARKDOWN.replace(b'matematica-basica', b'quimica')

    response = post(markdown=(io.BytesIO(markdown), 'artigo.md'))

    assert response.status_code == 201
    assert articles.by_id[8]['series'] == 'quimica'
    [warning] = response.json['warnings']
    assert '"quimica" is not in settings.SERIES' in warning


def test_an_ordem_that_is_not_a_number_is_refused(post, articles, uploader, purge):
    markdown = SERIES_MARKDOWN.replace(b'ordem: 2', b'ordem: segunda')

    response = post(markdown=(io.BytesIO(markdown), 'artigo.md'))

    assert response.status_code == 400
    assert 'ordem: segunda is not a whole number from 1 up.' in response.json['errors']
    assert_nothing_happened(articles, uploader, purge)


# Video


VIDEO_MARKDOWN = MARKDOWN.replace(
    b'status: pronto', b'video: https://youtu.be/dQw4w9WgXcQ?si=x\nstatus: pronto'
)


def test_the_video_is_stored_as_a_watch_link(post, articles):
    response = post(markdown=(io.BytesIO(VIDEO_MARKDOWN), 'artigo.md'))

    assert response.status_code == 201
    assert response.json['warnings'] == []
    assert (
        articles.by_id[8]['video_url'] == 'https://www.youtube.com/watch?v=dQw4w9WgXcQ'
    )


def test_front_matter_without_a_video_clears_it(post, articles):
    post(markdown=(io.BytesIO(VIDEO_MARKDOWN), 'artigo.md'))

    post()

    assert articles.by_id[8]['video_url'] is None


def test_a_video_on_another_site_is_refused(post, articles, uploader, purge):
    markdown = VIDEO_MARKDOWN.replace(b'youtu.be', b'vimeo.com')

    response = post(markdown=(io.BytesIO(markdown), 'artigo.md'))

    assert response.status_code == 400
    assert any('is not a link to a YouTube video' in e for e in response.json['errors'])
    assert_nothing_happened(articles, uploader, purge)


# Warnings and errors


def test_warnings_come_back_with_the_save(post, articles, purge):
    purge.error = cache.PurgeError('Vercel answered 403 for production')

    response = post(**{'images[]': None})

    assert response.status_code == 201
    assert articles.saved
    missing, not_cleared = response.json['warnings']
    assert 'imagens/Figura 1.png' in missing
    assert 'Vercel answered 403' in not_cleared


@pytest.mark.parametrize(
    ('fields', 'message'),
    [
        ({'slug': None}, 'slug field is missing'),
        ({'slug': '  '}, 'slug field is missing'),
        ({'slug': 'Not A Slug'}, 'lowercase letters, digits and dashes'),
        ({'markdown': None}, 'markdown file is missing'),
        ({'markdown': (io.BytesIO(b'so texto'), 'artigo.md')}, 'title is empty'),
        ({'cover': (io.BytesIO(SVG), 'capa.svg')}, 'capa.svg is an SVG'),
        ({'images[]': [(io.BytesIO(b'x'), 'x.png')]}, 'x.png is not a PNG'),
    ],
)
def test_a_bad_article_is_refused(post, articles, uploader, purge, fields, message):
    response = post(**fields)

    assert response.status_code == 400
    assert any(message in error for error in response.json['errors'])
    assert_nothing_happened(articles, uploader, purge)


def test_a_failed_upload_saves_nothing(post, articles, purge, monkeypatch):
    def broken(*_args):
        raise ConnectionError('Blob is down')

    monkeypatch.setattr(website.api, 'uploader', broken)

    response = post()

    assert response.status_code == 502
    assert response.json['errors']
    assert articles.saved == []
    assert purge.calls == 0


def test_too_large_a_request_is_413(app, post, articles):
    app.config['MAX_CONTENT_LENGTH'] = 1000

    response = post()

    assert response.status_code == 413
    assert '4.5 MB' in response.json['errors'][0]
    assert articles.saved == []


def test_a_scheduled_article_comes_back_with_a_preview_link(app, post):
    future = MARKDOWN.replace(b'2026-11-02', b'2026-12-20')

    link = post(markdown=(io.BytesIO(future), 'artigo.md')).json['preview_url']

    path = link.removeprefix(settings.SITE_URL)
    slug = path.split('?')[0].rsplit('/', 1)[1]
    token = path.split('?preview=')[1]
    assert link.startswith(f'{settings.SITE_URL}/articles/')
    with app.test_request_context():
        assert preview.opens(token, slug)


def test_a_published_article_has_no_preview_link(post):
    assert 'preview_url' not in post().json


def test_a_hidden_scheduled_article_has_no_preview_link(post, articles):
    articles.by_id[7]['hidden'] = True
    future = MARKDOWN.replace(b'2026-11-02', b'2026-12-20')

    response = post(slug='old', markdown=(io.BytesIO(future), 'artigo.md'))

    assert 'preview_url' not in response.json
