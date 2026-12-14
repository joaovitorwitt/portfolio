import base64
import hashlib
import re

import pytest

from website import security

CSP = (
    'Content-Security-Policy-Report-Only'
    if security.REPORT_ONLY
    else 'Content-Security-Policy'
)


def assert_security_headers(response):
    assert response.headers['X-Content-Type-Options'] == 'nosniff'
    assert response.headers['Referrer-Policy'] == 'strict-origin-when-cross-origin'
    assert 'camera=()' in response.headers['Permissions-Policy']
    policy = response.headers[CSP]
    assert "default-src 'self'" in policy
    assert "frame-ancestors 'none'" in policy
    assert "object-src 'none'" in policy


@pytest.mark.parametrize(
    'path',
    [
        '/',
        '/about',
        '/articles',
        '/articles?q=newest',
        '/articles/newest',
        '/projects',
        '/projects/a-project',
        '/rss.xml',
        '/sitemap.xml',
        '/robots.txt',
        '/health',
        '/admin/login',
    ],
)
def test_every_page_carries_the_security_headers(client, path):
    response = client.get(path)

    assert response.status_code == 200
    assert_security_headers(response)


@pytest.mark.parametrize(
    ('path', 'status'),
    [
        ('/nope', 404),
        ('/articles/stop-studying-programming', 410),
        ('/admin', 302),
    ],
)
def test_errors_and_redirects_carry_them_too(client, path, status):
    response = client.get(path)

    assert response.status_code == status
    assert_security_headers(response)


def test_a_refused_api_call_carries_them(client, monkeypatch):
    monkeypatch.setattr('settings.PUBLISH_TOKEN_HASH', '')

    response = client.post('/api/articles')

    assert response.status_code == 401
    assert response.is_json
    assert_security_headers(response)


def test_a_304_carries_them(client):
    etag = client.get('/about').headers['ETag']

    response = client.get('/about', headers={'If-None-Match': etag})

    assert response.status_code == 304
    assert_security_headers(response)


def test_the_policy_allows_the_youtube_thumbnail_and_player(client):
    policy = client.get('/').headers[CSP]

    img_src = re.search(r'img-src ([^;]+)', policy).group(1).split()
    frame_src = re.search(r'frame-src ([^;]+)', policy).group(1).split()
    assert 'https://i.ytimg.com' in img_src
    assert frame_src == ['https://www.youtube-nocookie.com']


def test_admin_pages_still_refuse_frames(client):
    assert client.get('/admin/login').headers['X-Frame-Options'] == 'DENY'


def test_the_policy_allows_exactly_the_inline_script_the_page_renders(client):
    response = client.get('/')
    # The only inline script that runs: JSON-LD is data, and the rest have src.
    inline = re.findall(r'<script>(.*?)</script>', response.text, re.DOTALL)
    assert len(inline) == 1

    digest = base64.b64encode(hashlib.sha256(inline[0].encode()).digest()).decode()
    script_src = re.search(r'script-src ([^;]+)', response.headers[CSP]).group(1)

    assert script_src.split() == ["'self'", f"'sha256-{digest}'"]


def test_no_template_has_another_inline_script(client):
    """A second inline script would need its own hash, or the browser blocks it."""
    for path in ('/', '/about', '/articles', '/articles/newest', '/projects/a-project'):
        html = client.get(path).text
        assert len(re.findall(r'<script>', html)) == 1, path
        assert not re.search(r'\son[a-z]+=', html), path
