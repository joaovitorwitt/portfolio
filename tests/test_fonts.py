"""The fonts are served by the site itself, not by Google Fonts."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / 'public'
FONTS = PUBLIC / 'fonts'
TEMPLATES = ROOT / 'website' / 'templates'
GLOBALS_CSS = PUBLIC / 'css' / 'globals.css'

FONT_FACE = re.compile(r'@font-face\s*\{(.*?)\}', re.S)
URL = re.compile(r'url\(\s*["\']?([^"\')]+)["\']?\s*\)')


def font_faces() -> list[str]:
    return FONT_FACE.findall(GLOBALS_CSS.read_text(encoding='utf-8'))


def test_no_template_loads_google_fonts():
    for template in TEMPLATES.rglob('*.html'):
        text = template.read_text(encoding='utf-8')
        assert 'fonts.googleapis.com' not in text, template
        assert 'fonts.gstatic.com' not in text, template


def test_every_font_face_url_exists_under_public_fonts():
    urls = [url for rule in font_faces() for url in URL.findall(rule)]
    assert urls
    for url in urls:
        assert url.startswith('/fonts/'), url
        assert (PUBLIC / url.split('?')[0].lstrip('/')).is_file(), url


def test_both_families_have_latin_and_latin_ext_with_swap():
    rules = font_faces()
    for family in ('Playfair Display', 'Poppins'):
        own = [rule for rule in rules if f'"{family}"' in rule]
        assert len(own) == 2, family
        assert all('font-display: swap' in rule for rule in own), family
        assert all('unicode-range' in rule for rule in own), family


def test_licenses_sit_next_to_the_fonts():
    for name in ('OFL-playfair-display.txt', 'OFL-poppins.txt'):
        assert 'SIL Open Font License' in (FONTS / name).read_text(encoding='utf-8')


def test_preloaded_fonts_exist():
    base = (TEMPLATES / 'base.html').read_text(encoding='utf-8')
    preloads = re.findall(
        r'<link rel="preload" href="\{\{ asset_url\(\'([^\']+)\'\) \}\}" as="font"',
        base,
    )
    assert preloads
    for href in preloads:
        assert (PUBLIC / href.lstrip('/')).is_file(), href
