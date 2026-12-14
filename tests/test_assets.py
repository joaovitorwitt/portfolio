"""Versioned asset URLs and the long cache vercel.json gives them."""

import json
import re
from pathlib import Path

from website import assets

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / 'public'
TEMPLATES = ROOT / 'website' / 'templates'

IMMUTABLE = 'public, max-age=31536000, immutable'

# A literal asset path in a template, with or without a query string.
LITERAL_ASSET = re.compile(r'(?:href|src)="/(?:css|js|fonts)/')
CSS_FONT_URL = re.compile(r'url\("(/fonts/[^"?]+)\?v=([0-9a-f]+)"\)')


def test_same_content_same_version_new_content_new_version(tmp_path):
    (tmp_path / 'css').mkdir()
    sheet = tmp_path / 'css' / 'site.css'
    sheet.write_text('body { color: red; }')

    first = assets.versioned_url('/css/site.css', tmp_path)
    assert re.fullmatch(r'/css/site\.css\?v=[0-9a-f]{10}', first)
    assert assets.versioned_url('/css/site.css', tmp_path) == first

    sheet.write_text('body { color: blue; }')
    assert assets.versioned_url('/css/site.css', tmp_path) != first


def test_missing_file_is_served_unversioned(tmp_path):
    # Without ?v= vercel.json applies no immutable cache, so this stays safe.
    assert assets.versioned_url('/css/gone.css', tmp_path) == '/css/gone.css'


def test_asset_url_hashes_the_real_file():
    url = assets.asset_url('/css/site.css')
    assert url == f'/css/site.css?v={assets.file_version(PUBLIC / "css/site.css")}'


def test_no_template_links_an_asset_without_asset_url():
    for template in TEMPLATES.rglob('*.html'):
        text = template.read_text(encoding='utf-8')
        assert not LITERAL_ASSET.search(text), template


def test_every_asset_url_in_templates_points_at_a_file():
    for template in TEMPLATES.rglob('*.html'):
        text = template.read_text(encoding='utf-8')
        for url in re.findall(r"asset_url\('([^']+)'\)", text):
            assert (PUBLIC / url.lstrip('/')).is_file(), (template, url)


def test_rendered_pages_carry_versions(client):
    html = client.get('/does-not-exist').get_data(as_text=True)
    assert re.search(r'href="/css/globals\.css\?v=[0-9a-f]{10}"', html)
    assert re.search(r'src="/js/theme\.js\?v=[0-9a-f]{10}"', html)
    assert re.search(
        r'href="/fonts/poppins-400-latin\.woff2\?v=[0-9a-f]{10}" as="font"', html
    )


def test_font_urls_in_css_match_the_files():
    """
    CSS can't call asset_url, so globals.css spells the versions out. A font
    that changes without its version changing would stay stuck in browsers for
    a year; this fails instead. The preload in base.html must use the very same
    URL, or the browser downloads the font twice.
    """
    css = (PUBLIC / 'css' / 'globals.css').read_text(encoding='utf-8')
    urls = CSS_FONT_URL.findall(css)
    assert len(urls) == 4
    assert 'url("/fonts/' not in CSS_FONT_URL.sub('', css)
    for url, version in urls:
        assert version == assets.file_version(PUBLIC / url.lstrip('/')), url
        assert assets.asset_url(url) == f'{url}?v={version}'


def vercel_config() -> dict:
    return json.loads((ROOT / 'vercel.json').read_text(encoding='utf-8'))


def cache_rules() -> dict[str, dict]:
    return {rule['source']: rule for rule in vercel_config()['headers']}


def cache_control(rule: dict) -> str:
    (value,) = [h['value'] for h in rule['headers'] if h['key'] == 'Cache-Control']
    return value


def test_versioned_css_js_and_fonts_are_immutable():
    rules = cache_rules()
    for directory in ('css', 'js', 'fonts'):
        rule = rules[f'/{directory}/(.*)']
        assert cache_control(rule) == IMMUTABLE
        # Only with ?v=: an unversioned URL must never be frozen for a year.
        assert rule['has'] == [{'type': 'query', 'key': 'v'}]


def test_icons_are_cached_for_a_day():
    rules = cache_rules()
    for icon in ('/favicon.ico', '/apple-touch-icon.png'):
        assert cache_control(rules[icon]) == 'public, max-age=86400'


def test_function_bundle_keeps_the_hashed_directories():
    """On Vercel asset_url reads these files from the function's own copy."""
    excluded = vercel_config()['functions']['app.py']['excludeFiles']
    assert 'public/**' not in excluded
    for directory in ('css', 'js', 'fonts'):
        assert f'public/{directory}' not in excluded
