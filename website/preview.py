"""
Preview links for scheduled articles: /articles/<slug>?preview=<token>.

The token is the slug signed with SECRET_KEY under its own salt, so it opens
that one article and nothing else, and only for MAX_AGE. It shows up in the
articles repository's public Action log, which is fine: the text it unlocks is
already public there. A bad, expired or foreign token is treated as absent.
"""

from datetime import datetime

from flask import current_app, url_for
from itsdangerous import BadSignature, URLSafeTimedSerializer

import settings
from website.filters import format_date

SALT = 'article-preview'
MAX_AGE = 7 * 24 * 3600


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.secret_key, salt=SALT)


def token(slug: str) -> str:
    return _serializer().dumps(slug)


def path(slug: str) -> str:
    return url_for('pages.article', slug=slug, preview=token(slug))


def url(slug: str) -> str:
    return settings.SITE_URL + path(slug)


def opens(token_value: str | None, slug: str) -> bool:
    """Whether the token was made for this slug and hasn't expired."""
    if not token_value:
        return False

    try:
        signed_slug = _serializer().loads(token_value, max_age=MAX_AGE)
    except BadSignature:
        return False

    return signed_slug == slug


def release_time(value: datetime) -> str:
    """'21 de dezembro de 2026, às 9h' (or 'às 9h30'), in Brasília time."""
    local = value.astimezone(settings.SITE_TIMEZONE)
    minutes = f'{local.minute:02d}' if local.minute else ''
    return f'{format_date(value)}, às {local.hour}h{minutes}'
