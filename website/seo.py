"""
JSON-LD structured data (schema.org), built as plain dicts. base.html renders
the `jsonld` a view passes with Jinja's `tojson`, which escapes `<`, `>` and `&`,
so nothing in a title can close the script tag.
"""

from datetime import datetime

import settings

LANGUAGE = 'pt-BR'


def absolute(url: str) -> str:
    """A site-relative URL made absolute; absolute ones are left alone."""
    return settings.SITE_URL + url if url.startswith('/') else url


def _person_id() -> str:
    return f'{settings.SITE_URL}/about#person'


def person() -> dict:
    return {
        '@type': 'Person',
        '@id': _person_id(),
        'name': settings.SITE_TITLE,
        'url': f'{settings.SITE_URL}/about',
        'image': absolute(settings.SITE_IMAGE),
        'sameAs': [link['url'] for link in settings.SOCIAL_LINKS],
    }


def home() -> dict:
    return {
        '@context': 'https://schema.org',
        '@graph': [
            {
                '@type': 'WebSite',
                '@id': f'{settings.SITE_URL}/#website',
                'name': settings.SITE_TITLE,
                'description': settings.SITE_DESCRIPTION,
                'url': f'{settings.SITE_URL}/',
                'inLanguage': LANGUAGE,
                'author': {'@id': _person_id()},
            },
            person(),
        ],
    }


def about() -> dict:
    return {'@context': 'https://schema.org'} | person()


def blog_posting(
    article: dict, url: str, modified_time: datetime | None = None
) -> dict:
    """
    `modified_time` is passed only when the article was edited after it was
    published, the same rule as article:modified_time.
    """
    data = {
        '@context': 'https://schema.org',
        '@type': 'BlogPosting',
        'headline': article['title'],
        'description': article['description'],
        'image': absolute(article['image_url'] or settings.SITE_IMAGE),
        'datePublished': article['created_at'].isoformat(),
        'author': {
            '@type': 'Person',
            'name': settings.SITE_TITLE,
            'url': f'{settings.SITE_URL}/about',
        },
        'inLanguage': LANGUAGE,
        'mainEntityOfPage': {'@type': 'WebPage', '@id': url},
        'url': url,
    }
    if modified_time:
        data['dateModified'] = modified_time.isoformat()
    if article['tags']:
        data['keywords'] = list(article['tags'])
    return data
