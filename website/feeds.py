"""
rss.xml and sitemap.xml, built as strings the way the Next.js route handlers
did, so the output stays byte-for-byte close to what feed readers and search
engines already have.
"""

import re
from email.utils import format_datetime

import settings

RSS_LIMIT = 50
# Only the most recent items carry the full body. An article with equations runs
# to about 80 KB of HTML, so 50 of them would near Vercel's 4.5 MB response cap.
FULL_TEXT_LIMIT = 20

# Same priorities and frequencies as the old src/app/sitemap.ts.
STATIC_ROUTES = (
    ('', 'monthly', 1),
    ('/about', 'yearly', 0.6),
    ('/articles', 'weekly', 0.8),
    ('/projects', 'monthly', 0.7),
)
ARTICLE_PRIORITY = 0.6
PROJECT_PRIORITY = 0.5

_XML_ESCAPES = (
    ('&', '&amp;'),
    ('<', '&lt;'),
    ('>', '&gt;'),
    ('"', '&quot;'),
    ("'", '&apos;'),
)


def escape_xml(value: str) -> str:
    for char, entity in _XML_ESCAPES:
        value = value.replace(char, entity)

    return value


# src="/img/x.png" or href="/articles/y", but not protocol-relative "//host".
_ROOT_RELATIVE = re.compile(r'\b(src|href)="/(?!/)')
_FRAGMENT = re.compile(r'\bhref="#')


def absolute_urls(html: str, page_url: str) -> str:
    """
    Feed readers show the body away from the site, with no base URL, so links
    from the root and in-page anchors (table of contents, footnotes) are made
    absolute.
    """
    html = _ROOT_RELATIVE.sub(rf'\1="{settings.SITE_URL}/', html)
    return _FRAGMENT.sub(f'href="{page_url}#', html)


def cdata(text: str) -> str:
    # "]]>" would end the section early: close it after "]]" and reopen before ">".
    return '<![CDATA[' + text.replace(']]>', ']]]]><![CDATA[>') + ']]>'


def _rss_item(article: dict, full_text: bool) -> str:
    url = f'{settings.SITE_URL}/articles/{article["slug"]}'
    categories = ''.join(
        f'\n      <category>{escape_xml(tag)}</category>'
        for tag in article.get('tags') or ()
    )
    content = ''
    if full_text and article.get('body_html'):
        body = absolute_urls(article['body_html'], url)
        content = f'\n      <content:encoded>{cdata(body)}</content:encoded>'

    return f"""
    <item>
      <title>{escape_xml(article['title'])}</title>
      <link>{url}</link>
      <guid>{url}</guid>
      <pubDate>{format_datetime(article['created_at'], usegmt=True)}</pubDate>
      <dc:creator>{escape_xml(settings.SITE_TITLE)}</dc:creator>{categories}
      <description>{escape_xml(article['description'])}</description>{content}
    </item>"""


def build_rss(articles: list[dict]) -> str:
    base = settings.SITE_URL
    items = ''.join(
        _rss_item(article, full_text=index < FULL_TEXT_LIMIT)
        for index, article in enumerate(articles)
    )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"
  xmlns:content="http://purl.org/rss/1.0/modules/content/"
  xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <title>{escape_xml(settings.SITE_TITLE)}</title>
    <link>{base}</link>
    <description>{escape_xml(settings.SITE_DESCRIPTION)}</description>
    <language>pt-br</language>
    <atom:link href="{base}/rss.xml" rel="self" type="application/rss+xml" />
    {items}
  </channel>
</rss>"""


def _url(loc: str, frequency: str, priority: float, lastmod=None) -> str:
    lastmod_tag = f'<lastmod>{lastmod.isoformat()}</lastmod>\n' if lastmod else ''
    return (
        f'<url>\n<loc>{escape_xml(loc)}</loc>\n{lastmod_tag}'
        f'<changefreq>{frequency}</changefreq>\n<priority>{priority}</priority>\n</url>\n'
    )


def build_sitemap(articles: list[dict], projects: list[dict]) -> str:
    base = settings.SITE_URL
    urls = [
        _url(base + path, frequency, priority)
        for path, frequency, priority in STATIC_ROUTES
    ]
    urls += [
        _url(
            f'{base}/articles/{a["slug"]}', 'monthly', ARTICLE_PRIORITY, a['created_at']
        )
        for a in articles
    ]
    urls += [
        _url(
            f'{base}/projects/{p["slug"]}', 'monthly', PROJECT_PRIORITY, p['created_at']
        )
        for p in projects
    ]

    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f'{"".join(urls)}</urlset>\n'
    )


def build_robots() -> str:
    return (
        'User-agent: *\n'
        'Disallow: /admin\n'
        'Disallow: /api\n'
        '\n'
        f'Sitemap: {settings.SITE_URL}/sitemap.xml\n'
    )
