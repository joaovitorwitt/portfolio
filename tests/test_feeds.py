from xml.etree import ElementTree

from conftest import SITE_URL, make_content

from website import feeds

SITEMAP = '{http://www.sitemaps.org/schemas/sitemap/0.9}'


def test_escape_xml_escapes_every_special_character():
    assert feeds.escape_xml('&<>"\'') == '&amp;&lt;&gt;&quot;&apos;'


def test_escape_xml_does_not_double_escape():
    assert feeds.escape_xml('a & b') == 'a &amp; b'


def test_rss_is_well_formed_with_special_characters():
    article = make_content('s', title='Tom & <Jerry>', description='"quoted" & more')

    root = ElementTree.fromstring(feeds.build_rss([article]))

    item = root.find('channel/item')
    assert item.findtext('title') == 'Tom & <Jerry>'
    assert item.findtext('description') == '"quoted" & more'


def test_rss_item_links_and_date():
    root = ElementTree.fromstring(feeds.build_rss([make_content('my-slug')]))

    item = root.find('channel/item')
    assert item.findtext('link') == f'{SITE_URL}/articles/my-slug'
    assert item.findtext('guid') == f'{SITE_URL}/articles/my-slug'
    assert item.findtext('pubDate') == 'Sat, 12 Oct 2024 15:30:00 GMT'


def test_rss_without_articles_is_still_valid():
    root = ElementTree.fromstring(feeds.build_rss([]))

    assert root.findall('channel/item') == []


def test_sitemap_lists_static_routes_articles_and_projects():
    root = ElementTree.fromstring(
        feeds.build_sitemap(
            [make_content('an-article')], [make_content('a-project', kind='project')]
        )
    )

    locations = [url.findtext(f'{SITEMAP}loc') for url in root]
    assert locations == [
        SITE_URL,
        f'{SITE_URL}/about',
        f'{SITE_URL}/articles',
        f'{SITE_URL}/projects',
        f'{SITE_URL}/articles/an-article',
        f'{SITE_URL}/projects/a-project',
    ]


def test_sitemap_only_content_pages_have_lastmod():
    root = ElementTree.fromstring(feeds.build_sitemap([make_content('a')], []))

    urls = list(root)
    assert urls[0].find(f'{SITEMAP}lastmod') is None
    assert urls[-1].findtext(f'{SITEMAP}lastmod') == '2024-10-12T15:30:00+00:00'


CONTENT = '{http://purl.org/rss/1.0/modules/content/}encoded'
DC_CREATOR = '{http://purl.org/dc/elements/1.1/}creator'


def _item(article):
    return ElementTree.fromstring(feeds.build_rss([article])).find('channel/item')


def test_rss_item_carries_the_full_body():
    item = _item(make_content('s', body_html='<p>Full <em>text</em></p>'))

    assert item.findtext(CONTENT) == '<p>Full <em>text</em></p>'
    assert item.findtext('description') == 'Description of s'


def test_rss_body_with_cdata_terminator_keeps_its_text():
    body = '<pre><code>a[b[0]]>c</code></pre>'

    assert _item(make_content('s', body_html=body)).findtext(CONTENT) == body


def test_rss_body_urls_become_absolute():
    body = (
        '<img src="/img/x.png"><a href="/articles/other">o</a>'
        '<a href="#intro">i</a><a href="https://example.com/">e</a>'
        '<img src="//cdn.example.com/y.png">'
    )

    content = _item(make_content('s', body_html=body)).findtext(CONTENT)

    assert f'src="{SITE_URL}/img/x.png"' in content
    assert f'href="{SITE_URL}/articles/other"' in content
    assert f'href="{SITE_URL}/articles/s#intro"' in content
    assert 'href="https://example.com/"' in content
    assert 'src="//cdn.example.com/y.png"' in content


def test_rss_tags_become_categories_and_item_has_creator():
    item = _item(make_content('s', tags=['física', 'a & b']))

    assert [c.text for c in item.findall('category')] == ['física', 'a & b']
    assert item.findtext(DC_CREATOR) == 'João Vitor Witt'


def test_rss_item_without_body_has_no_content():
    assert _item(make_content('s', body_html=None)).find(CONTENT) is None


def test_rss_only_the_most_recent_items_carry_the_body(monkeypatch):
    monkeypatch.setattr(feeds, 'FULL_TEXT_LIMIT', 2)
    articles = [make_content(f's{i}') for i in range(3)]

    items = ElementTree.fromstring(feeds.build_rss(articles)).findall('channel/item')

    assert [item.find(CONTENT) is not None for item in items] == [True, True, False]
    assert items[2].findtext('description') == 'Description of s2'
