import json

import pytest

from scripts import retire_images
from scripts.retire_images import back_up, prefixes, still_used, unbacked

BASE = 'https://store1.public.blob.vercel-storage.com/'
COVER = {
    'url': BASE + 'images/article/old/cover-aaa.png',
    'pathname': 'images/article/old/cover-aaa.png',
    'size': 5,
}
FIGURE = {
    'url': BASE + 'images/article/old/figure-bbb.png',
    'pathname': 'images/article/old/figure-bbb.png',
    'size': 3,
}
DATA = {COVER['url']: b'cover', FIGURE['url']: b'fig'}


def usage_row(**overrides) -> dict:
    return {
        'kind': 'article',
        'slug': 'new',
        'image_url': None,
        'body_md': None,
        'body_html': None,
    } | overrides


def test_prefixes_end_in_a_slash_so_slugs_dont_overlap():
    assert prefixes(['a-b', 'a']) == ['images/article/a/', 'images/article/a-b/']


def test_every_retired_slug_gets_a_prefix():
    assert len(prefixes(retire_images.RETIRED_ARTICLES)) == 14


def test_still_used_finds_covers_and_inline_images():
    rows = [
        usage_row(slug='a', image_url=COVER['url']),
        usage_row(slug='b', body_md=f'![x]({FIGURE["url"]})'),
        usage_row(slug='c', body_html='nothing here'),
    ]

    assert still_used([COVER, FIGURE], rows) == {
        COVER['url']: ['article/a'],
        FIGURE['url']: ['article/b'],
    }


def test_back_up_writes_each_file_at_its_blob_path(tmp_path):
    entries = back_up([COVER, FIGURE], tmp_path, fetch=DATA.get)

    assert (tmp_path / COVER['pathname']).read_bytes() == b'cover'
    assert entries[FIGURE['url']]['size'] == 3
    assert unbacked([COVER, FIGURE], entries, tmp_path) == []


def test_back_up_stops_on_a_short_download(tmp_path):
    with pytest.raises(ValueError, match='downloaded 2 bytes'):
        back_up([COVER], tmp_path, fetch=lambda url: b'co')


def test_unbacked_notices_a_changed_or_missing_copy(tmp_path):
    entries = back_up([COVER, FIGURE], tmp_path, fetch=DATA.get)
    (tmp_path / COVER['pathname']).write_bytes(b'COVER')
    (tmp_path / FIGURE['pathname']).unlink()

    assert unbacked([COVER, FIGURE], entries, tmp_path) == [
        COVER['pathname'],
        FIGURE['pathname'],
    ]


@pytest.fixture
def script(monkeypatch, tmp_path):
    """main() against fakes: two images under one retired slug, unused rows."""
    deleted = []
    rows = [usage_row()]

    class Images:
        def usage(self):
            return rows

    monkeypatch.setattr(retire_images, 'RETIRED_ARTICLES', {'old': None})
    monkeypatch.setattr(
        retire_images,
        'list_blobs',
        lambda prefix: [COVER, FIGURE] if prefix == 'images/article/old/' else [],
    )
    monkeypatch.setattr(retire_images, 'download', DATA.get)
    monkeypatch.setattr(retire_images, 'delete_blobs', deleted.extend)
    monkeypatch.setattr(retire_images, 'ContentImages', Images)
    monkeypatch.setattr(retire_images, 'BACKUP_DIR', tmp_path)
    monkeypatch.setattr(retire_images, 'MANIFEST', tmp_path / 'manifest.json')

    def run(flag):
        monkeypatch.setattr('sys.argv', ['retire_images.py', flag])
        return retire_images.main()

    return run, rows, deleted, tmp_path


def test_dry_run_backs_up_and_deletes_nothing(script):
    run, _rows, deleted, backup_dir = script

    assert run('--dry-run') == 0
    assert deleted == []
    manifest = json.loads((backup_dir / 'manifest.json').read_text())
    assert set(manifest) == {COVER['url'], FIGURE['url']}


def test_apply_deletes_after_the_backup(script):
    run, _rows, deleted, backup_dir = script

    assert run('--apply') == 0
    assert deleted == [COVER['url'], FIGURE['url']]
    assert (backup_dir / FIGURE['pathname']).read_bytes() == b'fig'


def test_apply_refuses_while_a_row_still_uses_an_image(script):
    run, rows, deleted, _backup_dir = script
    rows.append(usage_row(slug='kept', body_md=f'![x]({FIGURE["url"]})'))

    assert run('--apply') == 1
    assert deleted == []


def test_apply_refuses_when_the_backup_does_not_match(script, monkeypatch):
    run, _rows, deleted, _backup_dir = script
    monkeypatch.setattr(retire_images, 'unbacked', lambda *args: ['x'])

    assert run('--apply') == 1
    assert deleted == []
