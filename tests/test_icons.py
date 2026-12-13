from pathlib import Path

from PIL import Image

PUBLIC = Path(__file__).resolve().parent.parent / 'public'


def test_favicon_is_small_and_has_a_32px_frame():
    favicon = PUBLIC / 'favicon.ico'

    assert favicon.stat().st_size < 20 * 1024
    with Image.open(favicon) as image:
        assert (32, 32) in image.ico.sizes()


def test_apple_touch_icon_is_180px():
    with Image.open(PUBLIC / 'apple-touch-icon.png') as image:
        assert image.size == (180, 180)
