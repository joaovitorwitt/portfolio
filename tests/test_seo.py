import json
import re
from datetime import UTC, datetime

from conftest import BLOB_URL, SITE_URL, FakeRepository

import settings
import website.views
from website import create_app

SCRIPT = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def jsonld(html: str) -> list[dict]:
    return [json.loads(block) for block in SCRIPT.findall(html)]


def article_page(monkeypatch, rows, **overrides) -> str:
    rows[0].update(overrides)
    monkeypatch.setattr(website.views, 'repository', FakeRepository(rows))
    return create_app().test_client().get('/articles/newest').text


def test_an_article_is_one_blog_posting(client):
    [data] = jsonld(client.get('/articles/newest').text)

    assert data['@context'] == 'https://schema.org'
    assert data['@type'] == 'BlogPosting'
    assert data['headline'] == 'Newest article'
    assert data['description'] == 'Description of newest'
    assert data['image'] == f'{BLOB_URL}/images/article/newest/abc123.png'
    assert data['datePublished'] == '2025-03-01T00:00:00+00:00'
    assert data['inLanguage'] == 'pt-BR'
    assert data['keywords'] == ['physics']
    assert data['author'] == {
        '@type': 'Person',
        'name': settings.SITE_TITLE,
        'url': f'{SITE_URL}/about',
    }
    assert data['mainEntityOfPage']['@id'] == f'{SITE_URL}/articles/newest'


def test_an_unedited_article_has_no_date_modified(client):
    [data] = jsonld(client.get('/articles/newest').text)

    assert 'dateModified' not in data


def test_an_edited_article_has_a_date_modified(monkeypatch, rows):
    html = article_page(
        monkeypatch, rows, updated_at=datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
    )

    [data] = jsonld(html)
    assert data['dateModified'] == '2026-11-02T12:00:00+00:00'


def test_an_article_without_a_cover_uses_the_site_image(monkeypatch, rows):
    [data] = jsonld(article_page(monkeypatch, rows, image_url=None))

    assert data['image'] == SITE_URL + settings.SITE_IMAGE


def test_an_article_without_tags_has_no_keywords(monkeypatch, rows):
    [data] = jsonld(article_page(monkeypatch, rows, tags=[]))

    assert 'keywords' not in data


def test_a_title_cannot_close_the_script(monkeypatch, rows):
    title = '</script><script>alert(1)</script> & "aspas"'

    html = article_page(monkeypatch, rows, title=title)

    [data] = jsonld(html)
    assert data['headline'] == title
    assert '<script>alert(1)' not in html


def test_the_home_page_has_the_website_and_the_person(client):
    [data] = jsonld(client.get('/').text)

    by_type = {node['@type']: node for node in data['@graph']}
    assert by_type['WebSite']['url'] == f'{SITE_URL}/'
    assert by_type['WebSite']['inLanguage'] == 'pt-BR'
    assert by_type['WebSite']['author'] == {'@id': by_type['Person']['@id']}
    assert by_type['Person']['name'] == settings.SITE_TITLE
    assert by_type['Person']['sameAs'] == [
        link['url'] for link in settings.SOCIAL_LINKS
    ]


def test_the_about_page_has_the_same_person(client):
    [home] = jsonld(client.get('/').text)
    [about] = jsonld(client.get('/about').text)

    person = next(node for node in home['@graph'] if node['@type'] == 'Person')
    assert about == {'@context': 'https://schema.org'} | person


def test_other_pages_have_no_structured_data(client):
    for path in ('/articles', '/projects', '/projects/a-project'):
        assert jsonld(client.get(path).text) == []
