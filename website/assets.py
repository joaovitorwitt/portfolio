"""
Versioned URLs for the CSS, JavaScript and fonts in public/.

vercel.json tells browsers to keep /css/, /js/ and /fonts/ for a year without
asking again, but only when the URL carries ?v=. The version is a hash of the
file, so a changed file gets a new URL and the old copy is never used again.

Vercel serves public/ from its CDN and leaves it out of the function, so the
hashes can't be computed at runtime there. They live in asset_versions.json,
committed next to this file. After changing anything in those directories run

    ./run.sh assets

which also updates the font URLs in globals.css (CSS can't call asset_url).
tests/test_assets.py fails while the file is stale.
"""

import hashlib
import json
import logging
import re
from functools import cache
from pathlib import Path

log = logging.getLogger(__name__)

PUBLIC_DIR = Path(__file__).resolve().parent.parent / 'public'
MANIFEST = Path(__file__).resolve().parent / 'asset_versions.json'

VERSIONED_DIRS = ('css', 'js', 'fonts')
VERSION_LENGTH = 10

GLOBALS_CSS = 'css/globals.css'
CSS_FONT_URL = re.compile(r'url\("(/fonts/[^"?]+)(?:\?[^"]*)?"\)')


def file_version(path: Path) -> str:
    """
    The first 10 hex digits of the file's SHA-256, as git stores it: on
    Windows, core.autocrlf checks text files out with CRLF, but Vercel deploys
    and serves the LF bytes. Binary files (fonts) are hashed as they are.
    """
    data = path.read_bytes()
    if b'\0' not in data:
        data = data.replace(b'\r\n', b'\n')
    return hashlib.sha256(data).hexdigest()[:VERSION_LENGTH]


def compute_versions(root: Path) -> dict[str, str]:
    """{'/css/site.css': '<hash>', ...} for every file under the versioned dirs."""
    return {
        '/' + path.relative_to(root).as_posix(): file_version(path)
        for directory in VERSIONED_DIRS
        if (root / directory).is_dir()
        for path in sorted((root / directory).rglob('*'))
        if path.is_file()
    }


def versioned_url(url: str, versions: dict[str, str]) -> str:
    version = versions.get(url)
    if version is None:
        # Without ?v= vercel.json applies no long cache, so the page still
        # works, just with the old revalidate-every-visit behaviour.
        log.warning('asset_url: %s has no version, serving it unversioned', url)
        return url
    return f'{url}?v={version}'


@cache
def load_manifest() -> dict[str, str]:
    return json.loads(MANIFEST.read_text(encoding='utf-8'))


@cache
def asset_url(url: str) -> str:
    """'/css/site.css' -> '/css/site.css?v=<hash>'."""
    return versioned_url(url, load_manifest())


def version_css_fonts(css: str, root: Path) -> str:
    """Rewrites every url("/fonts/...") in a stylesheet with the font's hash."""

    def versioned(match: re.Match) -> str:
        url = match.group(1)
        return f'url("{url}?v={file_version(root / url.lstrip("/"))}")'

    return CSS_FONT_URL.sub(versioned, css)


def update(root: Path = PUBLIC_DIR, manifest: Path = MANIFEST) -> None:
    """
    Fonts first: their versions are written into globals.css, which changes
    globals.css's own hash.
    """
    css_path = root / GLOBALS_CSS
    css = css_path.read_bytes().decode('utf-8')
    new_css = version_css_fonts(css, root)
    if new_css != css:
        # Bytes, so the file keeps its own line endings.
        css_path.write_bytes(new_css.encode('utf-8'))

    text = json.dumps(compute_versions(root), indent=2) + '\n'
    manifest.write_bytes(text.encode('utf-8'))


def register(app):
    app.add_template_global(asset_url)


if __name__ == '__main__':
    update()
    print(f'Wrote {MANIFEST.relative_to(PUBLIC_DIR.parent)}')
