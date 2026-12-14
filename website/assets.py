"""
Versioned URLs for the CSS, JavaScript and fonts in public/.

vercel.json tells browsers to keep /css/, /js/ and /fonts/ for a year without
asking again, but only when the URL carries ?v=. The version is a hash of the
file, so a changed file gets a new URL and the old copy is never used again.

On Vercel these directories ship inside the function too (see excludeFiles in
vercel.json): the function hashes the same bytes the CDN serves.
"""

import hashlib
import logging
from functools import cache
from pathlib import Path

log = logging.getLogger(__name__)

PUBLIC_DIR = Path(__file__).resolve().parent.parent / 'public'

VERSION_LENGTH = 10


def file_version(path: Path) -> str:
    """The first 10 hex digits of the file's SHA-256."""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:VERSION_LENGTH]


def versioned_url(url: str, root: Path) -> str:
    path = root / url.lstrip('/')
    try:
        version = file_version(path)
    except OSError:
        # Without ?v= vercel.json applies no long cache, so the page still
        # works, just with the old revalidate-every-visit behaviour.
        log.warning('asset_url: %s not found, serving it unversioned', path)
        return url
    return f'{url}?v={version}'


@cache
def asset_url(url: str) -> str:
    """
    '/css/site.css' -> '/css/site.css?v=<hash>'. Hashed once per process:
    files in public/ only change with a deploy, which starts a new one.
    """
    return versioned_url(url, PUBLIC_DIR)


def register(app):
    app.add_template_global(asset_url)
