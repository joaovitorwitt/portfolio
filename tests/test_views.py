import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import BLOB_URL, NOW, SITE_URL, FakeRepository, make_content

import settings
import website.views
from website import create_app
from website import preview as preview_links


@pytest.mark.parametrize(
    'path',
    [
        '/',
        '/about',
        '/articles',
        '/articles/newest',
        '/projects',
        '/projects/a-project',
        '/rss.xml',
        '/sitemap.xml',
        '/robots.txt',
        '/health',
    ],
)
def test_route_responds(client, path):
    assert client.get(path).status_code == 200


@pytest.mark.parametrize(
    'path',
    [
        '/nope',
        '/articles/nope',
        '/projects/nope',
        # Same slug, wrong kind: the kinds don't share URLs.
        '/articles/a-project',
        '/projects/newest',
    ],
)
def test_unknown_urls_are_real_404s(client, path):
    response = client.get(path)

    assert response.status_code == 404
    assert 'text/html' in response.content_type


def test_home_shows_the_latest_three_articles_only(client, rows):
    oldest = rows[2]['created_at'].replace(year=2000)
    rows.append(
        rows[0] | {'slug': 'fourth', 'title': 'Should be cut off', 'created_at': oldest}
    )

    html = client.get('/').text

    assert 'Newest article' in html
    assert 'Oldest article' in html
    assert 'Should be cut off' not in html


def test_article_list_is_newest_first_without_projects(client):
    html = client.get('/articles').text

    assert html.index('Newest article') < html.index('Middle article')
    assert html.index('Middle article') < html.index('Oldest article')
    assert 'A project' not in html


def test_article_detail_renders_the_body_as_html(client):
    assert '<p>Body of newest</p>' in client.get('/articles/newest').text


def test_article_detail_relates_only_other_articles_with_the_same_tag(client):
    html = client.get('/articles/newest').text

    assert '/articles/middle' in html
    assert '/articles/oldest' not in html


def test_article_without_tags_has_no_related_articles(client, rows):
    rows[0]['tags'] = []

    html = client.get('/articles/newest').text

    assert 'Related articles' not in html


def test_article_canonical_url_uses_the_site_url(client):
    assert f'{SITE_URL}/articles/newest' in client.get('/articles/newest').text


def test_feeds_have_xml_content_types(client):
    assert client.get('/rss.xml').mimetype == 'application/rss+xml'
    assert client.get('/sitemap.xml').mimetype == 'application/xml'


def test_robots_txt_keeps_crawlers_out_of_admin_and_points_at_the_sitemap(client):
    response = client.get('/robots.txt')

    assert response.mimetype == 'text/plain'
    assert 'User-agent: *' in response.text
    assert 'Disallow: /admin\n' in response.text
    assert 'Disallow: /api\n' in response.text
    assert f'Sitemap: {settings.SITE_URL}/sitemap.xml' in response.text
    assert 's-maxage=' in response.headers['Vercel-CDN-Cache-Control']


def test_feeds_list_the_content(client):
    assert f'{SITE_URL}/articles/newest' in client.get('/rss.xml').text
    assert f'{SITE_URL}/projects/a-project' in client.get('/sitemap.xml').text


def test_pages_are_cached_by_the_cdn_and_checked_by_browsers(client):
    response = client.get('/articles')

    assert response.headers['Cache-Control'] == 'public, max-age=0, must-revalidate'
    assert 's-maxage=' in response.headers['Vercel-CDN-Cache-Control']
    assert response.headers['Vercel-Cache-Tag'] == 'pages'


@pytest.mark.parametrize(
    'path',
    [
        '/',
        '/articles',
        '/articles?q=newest',
        '/articles/newest',
        '/rss.xml',
        '/sitemap.xml',
        '/robots.txt',
    ],
)
def test_every_cached_page_carries_the_tag_the_admin_clears(client, path):
    assert client.get(path).headers['Vercel-Cache-Tag'] == 'pages'


def test_repeat_request_with_the_etag_gets_a_304(client):
    etag = client.get('/articles').headers['ETag']

    response = client.get('/articles', headers={'If-None-Match': etag})

    assert response.status_code == 304
    assert response.data == b''


@pytest.mark.parametrize('path', ['/nope', '/articles/nope', '/health'])
def test_errors_and_health_are_never_stored(client, path):
    response = client.get(path)

    assert 'no-store' in response.headers['Cache-Control']
    assert 'public' not in response.headers['Cache-Control']
    assert 'Vercel-CDN-Cache-Control' not in response.headers
    assert 'Vercel-Cache-Tag' not in response.headers


def test_public_files_do_not_get_page_cache_headers(client):
    response = client.get('/img/about.jpg')

    assert response.status_code == 200
    assert 'Vercel-CDN-Cache-Control' not in response.headers


def test_covers_carry_their_stored_size_and_alt(client):
    html = client.get('/articles/newest').text

    assert 'alt="Newest article" width="1000" height="500"' in html


def test_cover_without_a_stored_size_falls_back_to_16_by_9(monkeypatch, rows):
    rows[0] |= {'image_width': None, 'image_height': None}
    monkeypatch.setattr(website.views, 'repository', FakeRepository(rows))

    html = create_app().test_client().get('/articles/newest').text

    assert 'alt="Newest article" width="1920" height="1080"' in html


def test_covers_share_their_size_with_link_unfurls(client):
    html = client.get('/articles/newest').text

    assert '<meta property="og:image:width" content="1000">' in html
    assert '<meta property="og:image:height" content="500">' in html


def test_covers_are_resized_on_vercel(monkeypatch, client):
    monkeypatch.setattr(settings, 'ON_VERCEL', True)

    html = client.get('/articles/newest').text

    assert 'src="/_vercel/image?url=' in html
    assert 'srcset="/_vercel/image?url=' in html
    assert 'sizes="(max-width: 900px) 100vw, 900px"' in html


def home_with_projects(monkeypatch, rows, projects) -> str:
    articles = [row for row in rows if row['kind'] != 'project']
    repository = FakeRepository(articles + projects)
    monkeypatch.setattr(website.views, 'repository', repository)
    return create_app().test_client().get('/').text


def project_cards(html: str) -> list[str]:
    return re.findall(r'<a href="/projects/([^"]+)" class="portfolio-card', html)


def test_homepage_shows_the_three_most_recent_projects(monkeypatch, rows):
    projects = [
        make_content(f'p{n}', kind='project', created_at=NOW - timedelta(days=n))
        for n in (1, 2, 3, 4)
    ]
    html = home_with_projects(monkeypatch, rows, projects)

    assert project_cards(html) == ['p1', 'p2', 'p3']
    assert 'class="portfolio-card portfolio-card-3"' in html
    assert '<h3 class="card-title">Title of p1</h3>' in html
    assert '<span class="card-subtitle">Description of p2</span>' in html
    assert f'{BLOB_URL}/images/project/p3/abc123.png" alt="Title of p3"' in html
    assert 'p4' not in html


def test_homepage_never_shows_a_hidden_project(monkeypatch, rows):
    projects = [
        make_content('shown', kind='project', created_at=NOW - timedelta(days=2)),
        make_content(
            'secret', kind='project', created_at=NOW - timedelta(days=1), hidden=True
        ),
    ]
    html = home_with_projects(monkeypatch, rows, projects)

    assert project_cards(html) == ['shown']
    assert 'secret' not in html


def test_homepage_leaves_the_projects_section_out_without_projects(monkeypatch, rows):
    html = home_with_projects(monkeypatch, rows, [])

    assert html.count('<a href="/articles/') > 0
    assert 'id="portfolio"' not in html
    assert project_cards(html) == []


def test_no_template_hardcodes_a_project():
    templates = Path(website.__file__).parent / 'templates'
    for template in templates.rglob('*.html'):
        text = template.read_text(encoding='utf-8')
        for name in ('Halting', 'Quantum Programming', 'Physics Engine'):
            assert name not in text, (template, name)


def test_nothing_rendered_or_in_a_template_mentions_cloudinary(client):
    for path in (
        '/',
        '/about',
        '/articles',
        '/articles/newest',
        '/projects',
        '/rss.xml',
    ):
        assert 'cloudinary' not in client.get(path).text

    for template in Path('website/templates').rglob('*.html'):
        assert 'cloudinary' not in template.read_text(encoding='utf-8')


def article_with(monkeypatch, rows, **overrides):
    rows[0].update(overrides)
    monkeypatch.setattr(website.views, 'repository', FakeRepository(rows))
    return create_app().test_client().get('/articles/newest').text


def test_the_stored_body_is_shown_without_any_math_script(monkeypatch, rows):
    html = article_with(
        monkeypatch, rows, body_html='<p><math></math></p>', has_math=True
    )

    assert '<div class="article-body prose"><p><math></math></p></div>' in html
    assert 'cdn.jsdelivr.net' not in html
    assert 'prose.modules.css' in html


def test_an_article_page_loads_the_code_copy_script(client):
    html = client.get('/articles/newest').text

    assert re.search(
        r'<script src="/js/code-copy\.js\?v=[0-9a-f]{10}" defer></script>', html
    )


def test_an_article_without_a_body_has_no_code_copy_script(monkeypatch, rows):
    assert 'code-copy.js' not in article_with(monkeypatch, rows, body_html='')


def test_inline_images_in_rendered_bodies_are_resized_on_vercel(monkeypatch, rows):
    monkeypatch.setattr(settings, 'ON_VERCEL', True)
    monkeypatch.setattr(settings, 'SECRET_KEY', 'x' * 64)
    src = f'{BLOB_URL}/images/article/newest/inline.png'

    html = article_with(
        monkeypatch,
        rows,
        body_html=f'<figure><img src="{src}" alt="a" width="1920" height="1080"></figure>',
    )

    assert '<figure><img src="/_vercel/image?url=' in html
    assert 'sizes="(max-width: 720px) 100vw, 680px"' in html


def test_reading_time_comes_from_the_stored_word_count(monkeypatch, rows):
    html = article_with(monkeypatch, rows, body_html='<p>x</p>', word_count=1000)

    assert '5 min de leitura' in html


TOC = [{'level': 2, 'id': f'section-{n}', 'text': f'Section {n}'} for n in range(3)]


def test_three_headings_get_a_table_of_contents(monkeypatch, rows):
    html = article_with(monkeypatch, rows, body_html='<p>x</p>', toc=TOC)

    assert '<details class="toc toc-collapsed">' in html
    assert '<nav class="toc toc-side" aria-label="Sumário">' in html
    assert html.count('<a href="#section-1">Section 1</a>') == 2


def test_two_headings_are_not_worth_a_table_of_contents(monkeypatch, rows):
    html = article_with(monkeypatch, rows, body_html='<p>x</p>', toc=TOC[:2])

    assert 'class="toc' not in html
    assert 'has-toc' not in html


def test_previous_and_next_follow_the_publishing_order(client):
    html = client.get('/articles/middle').text

    assert (
        '<a href="/articles/oldest" class="article-pagination-link" rel="prev">' in html
    )
    assert (
        '<a href="/articles/newest" class="article-pagination-link is-next" rel="next">'
        in html
    )
    assert 'A project' not in html


def series_rows() -> list[dict]:
    """Three parts of a series published out of order, and one in another series."""
    return [
        make_content(
            'part-1',
            series='matematica-basica',
            series_order=1,
            created_at=datetime(2024, 1, 1, tzinfo=UTC),
        ),
        make_content(
            'other-series',
            series='fisica-basica',
            series_order=1,
            created_at=datetime(2024, 2, 1, tzinfo=UTC),
        ),
        make_content(
            'part-3',
            series='matematica-basica',
            series_order=3,
            created_at=datetime(2024, 3, 1, tzinfo=UTC),
        ),
        make_content(
            'part-2',
            series='matematica-basica',
            series_order=2,
            created_at=datetime(2024, 4, 1, tzinfo=UTC),
        ),
    ]


def series_page(monkeypatch, rows: list[dict], slug: str) -> str:
    monkeypatch.setattr(website.views, 'repository', FakeRepository(rows))
    return create_app().test_client().get(f'/articles/{slug}').text


def test_a_series_article_shows_its_place_and_the_series_in_order(monkeypatch):
    html = series_page(monkeypatch, series_rows(), 'part-2')

    assert '<summary>Parte 2 de 3 da série Matemática básica</summary>' in html
    box = html[html.index('<ol class="series-list">') :]
    box = box[: box.index('</ol>')]
    assert re.findall(r'<li>.*?</li>', box) == [
        '<li><a href="/articles/part-1">Title of part-1</a></li>',
        '<li><span aria-current="page">Title of part-2</span></li>',
        '<li><a href="/articles/part-3">Title of part-3</a></li>',
    ]
    assert 'other-series' not in box


def test_previous_and_next_still_follow_publication_across_series(monkeypatch):
    html = series_page(monkeypatch, series_rows(), 'part-3')

    assert (
        '<a href="/articles/other-series" class="article-pagination-link" rel="prev">'
        in html
    )
    assert (
        '<a href="/articles/part-2" class="article-pagination-link is-next" rel="next">'
        in html
    )


def test_unpublished_parts_leave_no_gap_in_the_count(monkeypatch):
    rows = series_rows()
    rows[3]['hidden'] = True

    html = series_page(monkeypatch, rows, 'part-3')

    assert 'Parte 2 de 2 da série Matemática básica' in html
    assert 'part-2' not in html


def test_an_unknown_series_shows_its_slug(monkeypatch):
    rows = series_rows()
    rows[1]['series'] = 'quimica'

    assert 'Parte 1 de 1 da série quimica' in series_page(
        monkeypatch, rows, 'other-series'
    )


def test_an_article_outside_a_series_has_no_series_box(client):
    assert 'series-box' not in client.get('/articles/middle').text


def test_the_newest_article_has_no_next_and_the_oldest_no_previous(client):
    assert 'rel="next"' not in client.get('/articles/newest').text
    assert 'rel="prev"' not in client.get('/articles/oldest').text


def test_an_unedited_article_has_no_modified_time(client):
    html = client.get('/articles/newest').text

    assert 'article:modified_time' not in html


def test_an_edited_article_tells_only_search_engines(monkeypatch, rows):
    html = article_with(
        monkeypatch, rows, updated_at=datetime(2026, 11, 2, 12, 0, tzinfo=UTC)
    )

    assert 'Atualizado em' not in html
    assert 'article:modified_time" content="2026-11-02T12:00:00+00:00"' in html


def test_the_title_is_the_only_h1(client):
    assert client.get('/articles/newest').text.count('<h1') == 1


# Document structure: one h1, one main and a skip link on every public page

PUBLIC_PAGES = [
    '/',
    '/about',
    '/articles',
    '/articles/newest',
    '/projects',
    '/projects/a-project',
    '/nope',
]


@pytest.mark.parametrize('path', PUBLIC_PAGES)
def test_every_page_has_one_h1_and_one_main_to_skip_to(client, path):
    html = client.get(path).text

    assert html.count('<h1') == 1
    assert html.count('<main') == 1
    assert '<main id="conteudo"' in html
    body = html.split('<body>', 1)[1].lstrip()
    assert body.startswith('<a class="skip-link" href="#conteudo">')


def test_home_headings_do_not_skip_levels(client):
    html = client.get('/').text

    assert '<h4' not in html
    assert '<h5' not in html
    # Three article cards and the fixture's one project.
    assert html.count('<h3 class="card-title">') == 4


def test_project_cards_use_h3(client):
    html = client.get('/projects').text

    assert '<h5' not in html
    assert '<h3 class="card-title">A project</h3>' in html


def test_the_project_title_is_the_h1(client):
    assert (
        '<h1 class="project-data-title">A project</h1>'
        in client.get('/projects/a-project').text
    )


def test_theme_toggle_starts_unpressed_for_theme_js_to_update(client):
    assert (
        'aria-label="Alternar modo escuro" aria-pressed="false"' in client.get('/').text
    )


# Search and tag filtering on /articles


@pytest.fixture
def searchable(monkeypatch, rows):
    rows[1]['body_text'] = 'Newton wrote <b>three</b> laws & more.'
    repository = FakeRepository(rows)
    monkeypatch.setattr(website.views, 'repository', repository)
    return repository


def test_article_list_has_a_search_form_that_works_without_javascript(client):
    html = client.get('/articles').text

    assert '<form class="search-form" method="get" action="/articles"' in html
    assert '<label class="search-label" for="search-q">' in html
    assert 'name="q" value=""' in html
    assert re.search(
        r'<script src="/js/search\.js\?v=[0-9a-f]{10}" defer></script>', html
    )


def test_plain_list_has_chips_with_all_active_and_no_noindex(client):
    html = client.get('/articles').text

    assert '<a class="tag-chip" href="/articles" aria-current="true">Todos</a>' in html
    assert (
        '<a class="tag-chip" href="/articles?tag=computer+science">Computer science</a>'
    ) in html
    assert 'noindex' not in html
    assert f'<link rel="canonical" href="{SITE_URL}/articles">' in html


def test_chips_leave_portuguese_prepositions_in_lowercase(client, rows):
    rows[0]['tags'] = ['ciência da computação']
    html = client.get('/articles?tag=ciência+da+computação').text

    assert '>Ciência da computação</a>' in html
    assert 'em Ciência da computação' in html
    assert 'Da Computação' not in html


def test_search_ranks_title_matches_first_with_a_count(searchable):
    html = create_app().test_client().get('/articles?q=middle').text

    assert searchable.searched == ('article', 'middle', None)
    assert '1 artigo para “middle”' in html
    assert '/articles/middle' in html
    assert '/articles/newest' not in html


@pytest.mark.usefixtures('searchable')
def test_search_shows_an_escaped_snippet_in_place_of_the_description():
    html = create_app().test_client().get('/articles?q=newton').text

    assert (
        '… <mark>Newton</mark> wrote &lt;b&gt;three&lt;/b&gt; laws &amp; more. …'
    ) in html
    assert 'Description of middle' not in html


@pytest.mark.usefixtures('searchable')
def test_search_pages_are_noindexed_and_canonical_to_the_list():
    html = create_app().test_client().get('/articles?q=newton').text

    assert '<meta name="robots" content="noindex">' in html
    assert f'<link rel="canonical" href="{SITE_URL}/articles">' in html


def test_chips_keep_the_query_and_mark_the_active_tag(searchable):
    html = create_app().test_client().get('/articles?q=article&tag=physics').text

    assert searchable.searched == ('article', 'article', 'physics')
    assert '<a class="tag-chip" href="/articles?q=article">Todos</a>' in html
    assert (
        '<a class="tag-chip" href="/articles?q=article&amp;tag=physics" '
        'aria-current="true">Physics</a>'
    ) in html
    assert '<input type="hidden" name="tag" value="physics">' in html
    assert '2 artigos para “article” em Physics' in html


def test_tag_alone_filters_the_list(client):
    html = client.get('/articles?tag=computer+science').text

    assert '/articles/oldest' in html
    assert '/articles/newest' not in html
    assert '1 artigo em Computer science' in html


@pytest.mark.usefixtures('searchable')
def test_no_results_offers_a_way_back():
    html = create_app().test_client().get('/articles?q=quantum').text

    assert 'Nenhum artigo encontrado para “quantum”.' in html
    assert '<a class="search-clear" href="/articles">Limpar busca</a>' in html


@pytest.mark.parametrize('q', ['', '   ', '\t'])
def test_an_empty_query_is_the_normal_list(searchable, q):
    response = create_app().test_client().get('/articles', query_string={'q': q})

    assert not hasattr(searchable, 'searched')
    assert '/articles/oldest' in response.text
    assert 'noindex' not in response.text


def test_a_long_query_is_cut_to_100_characters(searchable):
    create_app().test_client().get('/articles', query_string={'q': 'x' * 1024})

    assert searchable.searched[1] == 'x' * 100


@pytest.mark.parametrize('q', ["o'neil", r'back\slash', '100%', '<script>'])
def test_odd_characters_are_searched_and_escaped(searchable, q):
    response = create_app().test_client().get('/articles', query_string={'q': q})

    assert response.status_code == 200
    assert searchable.searched[1] == q
    assert '<script>' not in response.text.split('<body>')[1].replace(
        '<script src=', ''
    )


@pytest.mark.usefixtures('searchable')
def test_partial_returns_only_the_results():
    response = create_app().test_client().get('/articles?q=newton&partial=1')

    assert response.status_code == 200
    assert response.text.lstrip().startswith('<nav class="tag-chips"')
    assert '<html' not in response.text
    assert '<form' not in response.text
    assert response.headers['X-Robots-Tag'] == 'noindex'
    assert '<mark>Newton</mark>' in response.text


@pytest.mark.usefixtures('searchable')
@pytest.mark.parametrize('path', ['/articles?q=newton', '/articles?q=newton&partial=1'])
def test_search_pages_stay_cacheable_by_the_cdn(path):
    response = create_app().test_client().get(path)

    assert response.headers['Cache-Control'] == 'public, max-age=0, must-revalidate'
    assert 's-maxage=' in response.headers['Vercel-CDN-Cache-Control']
    assert response.headers['ETag']


# Portuguese as the default language


def test_pages_declare_portuguese(client):
    html = client.get('/').text

    assert '<html lang="pt-BR"' in html
    assert '<meta property="og:locale" content="pt_BR">' in html


def test_rss_declares_portuguese(client):
    assert '<language>pt-br</language>' in client.get('/rss.xml').text


def test_about_page_shows_the_photo_and_portuguese_copy(client):
    html = client.get('/about').text

    assert '<title>Sobre | João Vitor Witt</title>' in html
    assert 'src="/img/about.jpg" alt="Foto de João Vitor Witt"' in html
    assert '<h1 class="about-me-name">João Vitor Witt</h1>' in html
    assert 'Baixar currículo' in html
    assert 'pronounced' not in html


def test_resume_link_is_not_nested_in_a_button(client):
    html = client.get('/about').text

    assert '<a href="/resume/Resume.pdf" class="download-resume-btn" download>' in html
    assert '<button class="download-resume-btn">' not in html


def test_site_preview_image_exists():
    assert Path('public', settings.SITE_IMAGE.lstrip('/')).is_file()


@pytest.fixture
def hidden(rows):
    """Hides the middle article, which shares its tag with the newest."""
    rows[1]['hidden'] = True
    rows[1]['tags'] = ['physics', 'secret tag']
    return rows[1]


def test_a_hidden_article_is_a_404(client, hidden):
    assert client.get(f'/articles/{hidden["slug"]}').status_code == 404


@pytest.mark.parametrize(
    'path',
    ['/', '/articles', '/articles?tag=physics', '/articles?q=middle', '/rss.xml'],
)
def test_a_hidden_article_is_left_out_of_lists_search_and_feeds(client, hidden, path):
    text = client.get(path).text

    assert hidden['title'] not in text
    assert f'/articles/{hidden["slug"]}' not in text


def test_a_hidden_article_is_left_out_of_the_sitemap(client, hidden):
    assert f'/articles/{hidden["slug"]}' not in client.get('/sitemap.xml').text


def test_a_tag_used_only_by_hidden_articles_disappears(client, hidden):
    assert hidden['tags'][1] not in client.get('/articles').text


def test_neighbours_skip_a_hidden_article(client, hidden):
    newest = client.get('/articles/newest').text
    oldest = client.get('/articles/oldest').text

    assert hidden['title'] not in newest
    assert '/articles/oldest' in newest
    assert '/articles/newest' in oldest


@pytest.fixture
def scheduled(rows):
    """A new article dated an hour after the fake clock."""
    row = make_content(
        'upcoming',
        id=9,
        title='Upcoming article',
        tags=['physics', 'upcoming tag'],
        created_at=NOW + timedelta(hours=1),
    )
    rows.append(row)
    return row


def test_a_scheduled_article_is_a_404(client, scheduled):
    assert client.get(f'/articles/{scheduled["slug"]}').status_code == 404


@pytest.mark.parametrize(
    'path',
    [
        '/',
        '/articles',
        '/articles?tag=physics',
        '/articles?q=upcoming',
        '/articles/newest',
        '/rss.xml',
        '/sitemap.xml',
    ],
)
def test_a_scheduled_article_is_left_out_everywhere(client, scheduled, path):
    text = client.get(path).text

    assert scheduled['title'] not in text
    assert '/articles/upcoming' not in text
    assert 'upcoming tag' not in text


def test_a_scheduled_article_appears_once_its_time_comes(client, scheduled):
    website.views.repository.now = scheduled['created_at']

    assert client.get('/articles/upcoming').status_code == 200
    assert scheduled['title'] in client.get('/').text
    assert '/articles/upcoming' in client.get('/rss.xml').text
    assert '/articles/upcoming' in client.get('/articles/newest').text


OLD_SLUG = 'kinematics-in-one-dimension'


def test_the_deleted_articles_are_all_listed():
    assert len(website.views.RETIRED_ARTICLES) == 14


@pytest.mark.parametrize(
    'slug',
    sorted(slug for slug, new in website.views.RETIRED_ARTICLES.items() if not new),
)
def test_a_deleted_article_without_a_replacement_is_gone(client, slug):
    response = client.get(f'/articles/{slug}')

    assert response.status_code == 410
    assert 'Esta página foi removida.' in response.text
    assert 'no-store' in response.headers['Cache-Control']


def test_a_deleted_article_with_a_replacement_redirects_for_good(client, monkeypatch):
    monkeypatch.setitem(website.views.RETIRED_ARTICLES, OLD_SLUG, 'newest')

    response = client.get(f'/articles/{OLD_SLUG}')

    assert response.status_code == 301
    assert response.headers['Location'] == '/articles/newest'
    assert client.get(response.headers['Location']).status_code == 200


def test_an_article_published_under_an_old_slug_is_shown(client, rows):
    rows.append(rows[0] | {'slug': OLD_SLUG, 'title': 'Back again'})

    response = client.get(f'/articles/{OLD_SLUG}')

    assert response.status_code == 200
    assert 'Back again' in response.text


def test_old_slugs_are_only_retired_as_articles(client):
    assert client.get(f'/projects/{OLD_SLUG}').status_code == 404


def test_replacements_are_not_themselves_retired():
    replacements = {s for s in website.views.RETIRED_ARTICLES.values() if s}

    assert not replacements & website.views.RETIRED_ARTICLES.keys()


def test_pages_link_the_apple_touch_icon(client):
    html = client.get('/').text

    assert '<link rel="apple-touch-icon" href="/apple-touch-icon.png">' in html


def test_only_the_first_row_of_project_covers_loads_with_high_priority(
    monkeypatch,
):
    projects = [
        make_content(f'project-{n}', kind='project', title=f'Project {n}')
        for n in range(1, 5)
    ]
    monkeypatch.setattr(website.views, 'repository', FakeRepository(projects))
    html = create_app().test_client().get('/projects').text

    covers = [tag for tag in html.split('<img')[1:] if '/images/project/' in tag]
    assert len(covers) == 4
    assert all('fetchpriority="high"' in tag for tag in covers[:2])
    assert all('loading="lazy"' in tag for tag in covers[2:])
    assert not any('fetchpriority' in tag for tag in covers[2:])


@pytest.mark.parametrize('path', ['/', '/about'])
def test_every_social_profile_is_linked_with_its_label(client, path):
    html = client.get(path).text
    for link in settings.SOCIAL_LINKS:
        assert (
            f'<a href="{link["url"]}" target="_blank" class="list-link" '
            f'rel="noopener noreferrer" aria-label="{link["name"]}">'
        ) in html


def test_the_about_page_and_the_footer_list_the_same_profiles(client):
    footer = client.get('/').text.split('<footer', 1)[1]
    # The body only: the head names the same profiles in the JSON-LD sameAs.
    about = client.get('/about').text.split('<body', 1)[1].split('<footer', 1)[0]
    for link in settings.SOCIAL_LINKS:
        assert footer.count(link['url']) == 1
        assert about.count(link['url']) == 1


def test_social_profile_urls_live_only_in_settings():
    templates = Path(website.__file__).parent / 'templates'
    profiles = [link['url'] for link in settings.SOCIAL_LINKS]
    profiles += ['github.com/joaovitorwitt', 'instagram.com', 'youtube.com']
    for source in templates.rglob('*.html'):
        text = source.read_text(encoding='utf-8')
        for profile in profiles:
            assert profile not in text, f'{profile} in {source.name}'


def test_an_article_with_a_video_shows_its_thumbnail_link(monkeypatch):
    rows = [
        make_content(
            'with-video', video_url='https://www.youtube.com/watch?v=dQw4w9WgXcQ'
        )
    ]
    monkeypatch.setattr(website.views, 'repository', FakeRepository(rows))

    html = create_app().test_client().get('/articles/with-video').text

    assert (
        '<div class="video-embed" '
        'data-embed="https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ?autoplay=1" '
        'data-title="Title of with-video">'
    ) in html
    assert (
        '<a class="video-link" href="https://www.youtube.com/watch?v=dQw4w9WgXcQ">'
    ) in html
    assert 'src="https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"' in html
    assert 'Assistir ao vídeo' in html
    assert re.search(r'<script src="/js/video\.js\?v=\w+" defer>', html)
    assert '<iframe' not in html


@pytest.mark.parametrize(
    'video_url', [None, '', 'https://www.youtube.com/watch?v=x"><script>']
)
def test_an_article_without_a_good_video_shows_none(monkeypatch, video_url):
    rows = [make_content('no-video', video_url=video_url)]
    monkeypatch.setattr(website.views, 'repository', FakeRepository(rows))

    html = create_app().test_client().get('/articles/no-video').text

    assert 'video-embed' not in html
    assert 'video.js' not in html
    assert 'ytimg' not in html


ANALYTICS_SCRIPT = '/_vercel/insights/script.js'


@pytest.mark.parametrize('path', ['/', '/articles', '/articles/newest', '/about'])
def test_public_pages_load_web_analytics_on_vercel(monkeypatch, client, path):
    monkeypatch.setattr(settings, 'ON_VERCEL', True)

    assert f'<script src="{ANALYTICS_SCRIPT}" defer></script>' in client.get(path).text


@pytest.mark.parametrize('path', ['/', '/articles/newest'])
def test_web_analytics_stays_off_outside_vercel(client, path):
    assert ANALYTICS_SCRIPT not in client.get(path).text


# Preview links


def preview_path(client, slug: str) -> str:
    with client.application.test_request_context():
        return preview_links.path(slug)


def test_a_preview_link_shows_the_scheduled_article(client, scheduled):
    response = client.get(preview_path(client, 'upcoming'))

    assert response.status_code == 200
    assert scheduled['title'] in response.text
    assert 'Prévia: sai em 6 de dezembro de 2026, às 13h' in response.text


def test_the_preview_banner_gives_the_minutes_when_there_are_some(client, scheduled):
    scheduled['created_at'] += timedelta(minutes=30)

    text = client.get(preview_path(client, 'upcoming')).text

    assert 'às 13h30' in text


@pytest.mark.usefixtures('scheduled')
def test_a_preview_is_never_cached_nor_indexed(client):
    response = client.get(preview_path(client, 'upcoming'))

    assert 'no-store' in response.headers['Cache-Control']
    assert 'Vercel-CDN-Cache-Control' not in response.headers
    assert 'Vercel-Cache-Tag' not in response.headers
    assert response.headers['X-Robots-Tag'] == 'noindex'
    assert '<meta name="robots" content="noindex">' in response.text


def tampered(token: str) -> str:
    """One signature character changed, away from the last, which holds spare bits."""
    swap = 'A' if token[-5] != 'A' else 'B'
    return token[:-5] + swap + token[-4:]


@pytest.mark.usefixtures('scheduled')
@pytest.mark.parametrize(
    'query',
    [
        '',
        '?preview=',
        '?preview=nonsense',
        'TAMPERED',
        'OTHER',
    ],
)
def test_a_bad_preview_token_is_a_404(client, query):
    good = preview_path(client, 'upcoming').split('?')[1]
    if query == 'TAMPERED':
        query = '?' + tampered(good)
    elif query == 'OTHER':
        query = '?' + preview_path(client, 'newest').split('?')[1]

    assert client.get(f'/articles/upcoming{query}').status_code == 404


@pytest.mark.usefixtures('scheduled')
def test_an_expired_preview_token_is_a_404(monkeypatch, client):
    path = preview_path(client, 'upcoming')
    monkeypatch.setattr(preview_links, 'MAX_AGE', -1)

    assert client.get(path).status_code == 404


def test_a_hidden_article_has_no_preview(client, scheduled):
    scheduled['hidden'] = True

    assert client.get(preview_path(client, 'upcoming')).status_code == 404


@pytest.mark.usefixtures('scheduled')
def test_a_token_signed_with_another_key_is_a_404(monkeypatch, client):
    path = preview_path(client, 'upcoming')
    monkeypatch.setattr(client.application, 'secret_key', 'another key')

    assert client.get(path).status_code == 404


def test_a_preview_link_shows_the_normal_page_once_it_is_out(client, scheduled):
    path = preview_path(client, 'upcoming')
    website.views.repository.now = scheduled['created_at']

    response = client.get(path)

    assert response.status_code == 200
    assert 'Prévia' not in response.text
    assert 'Vercel-CDN-Cache-Control' in response.headers


@pytest.mark.parametrize(
    'path', ['/', '/articles', '/articles/newest', '/rss.xml', '/sitemap.xml']
)
def test_a_preview_leaves_the_article_out_everywhere_else(client, scheduled, path):
    client.get(preview_path(client, 'upcoming'))

    text = client.get(path).text

    assert scheduled['title'] not in text
    assert '/articles/upcoming' not in text


def test_a_preview_counts_the_article_in_its_series(client, rows, scheduled):
    for row in rows:
        if row['slug'] == 'newest':
            row |= {'series': 'basica', 'series_order': 1}
    scheduled |= {'series': 'basica', 'series_order': 2}

    text = client.get(preview_path(client, 'upcoming')).text

    assert 'Parte 2 de 2' in text


VERIFICATION_META = '<meta name="google-site-verification"'


@pytest.mark.parametrize('path', ['/', '/articles/newest', '/about'])
def test_search_console_tag_appears_when_set(monkeypatch, client, path):
    monkeypatch.setattr(settings, 'GOOGLE_SITE_VERIFICATION', 'abc-123_XYZ')

    html = client.get(path).text

    assert f'{VERIFICATION_META} content="abc-123_XYZ">' in html


def test_search_console_tag_is_absent_by_default(monkeypatch, client):
    monkeypatch.setattr(settings, 'GOOGLE_SITE_VERIFICATION', '')

    assert VERIFICATION_META not in client.get('/').text


def test_search_console_value_is_escaped(monkeypatch, client):
    monkeypatch.setattr(settings, 'GOOGLE_SITE_VERIFICATION', 'x"><script>')

    html = client.get('/').text

    assert f'{VERIFICATION_META} content="x&#34;&gt;&lt;script&gt;">' in html
    assert '"><script>' not in html
