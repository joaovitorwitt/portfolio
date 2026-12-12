"""
Backs up, then deletes, the Vercel Blob images of the English articles deleted
in #21: everything under images/article/<slug>/ for the slugs in
website.views.RETIRED_ARTICLES. Their pt-BR replacements get new slugs, and so
new folders.

    python scripts/retire_images.py --dry-run   # list, back up, delete nothing
    python scripts/retire_images.py --apply     # the same, then delete

Both download every image into backups/retired_images/, keeping its Blob path,
with a manifest.json of URL, size and SHA-256. --apply deletes only after every
file is in the backup with the size Blob reports, and refuses if any row of the
database still mentions one of the URLs. Reads BLOB_READ_WRITE_TOKEN from .env.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import settings  # noqa: E402, F401  loads .env, and with it the Blob token
from website.db import ContentImages, get_pool  # noqa: E402
from website.views import RETIRED_ARTICLES  # noqa: E402

BACKUP_DIR = Path(__file__).resolve().parent.parent / 'backups' / 'retired_images'
MANIFEST = BACKUP_DIR / 'manifest.json'


def prefixes(slugs) -> list[str]:
    """The trailing slash keeps one slug from matching another that starts with it."""
    return [f'images/article/{slug}/' for slug in sorted(slugs)]


def list_blobs(prefix: str) -> list[dict]:
    from vercel.blob.sync import query_blobs

    return [
        {'url': blob.url, 'pathname': blob.pathname, 'size': blob.size}
        for blob in query_blobs(prefix=prefix)
    ]


def download(url: str) -> bytes:
    request = Request(url, headers={'User-Agent': 'portfolio-backup'})
    with urlopen(request, timeout=60) as response:
        return response.read()


def delete_blobs(urls: list[str]) -> None:
    from vercel.blob.sync import delete_blob

    delete_blob(urls)


def still_used(blobs: list[dict], rows: list[dict]) -> dict[str, list[str]]:
    """Each blob URL that a row still mentions, with the rows mentioning it."""
    used = {}
    for blob in blobs:
        owners = [
            f'{row["kind"]}/{row["slug"]}'
            for row in rows
            if any(
                blob['url'] in (row[column] or '')
                for column in ('image_url', 'body_md', 'body_html')
            )
        ]
        if owners:
            used[blob['url']] = owners

    return used


def back_up(blobs: list[dict], backup_dir: Path, fetch=None) -> dict[str, dict]:
    """Writes each blob under backup_dir at its Blob path; returns manifest entries."""
    fetch = fetch or download
    entries = {}
    for blob in blobs:
        data = fetch(blob['url'])
        if len(data) != blob['size']:
            raise ValueError(
                f'{blob["pathname"]}: downloaded {len(data)} bytes, '
                f'Blob reports {blob["size"]}'
            )

        path = backup_dir / blob['pathname']
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        entries[blob['url']] = {
            'local_file': blob['pathname'],
            'size': len(data),
            'sha256': hashlib.sha256(data).hexdigest(),
        }

    return entries


def unbacked(blobs: list[dict], manifest: dict, backup_dir: Path) -> list[str]:
    """Blob paths with no local copy matching the manifest's size and hash."""
    missing = []
    for blob in blobs:
        entry = manifest.get(blob['url'])
        path = backup_dir / blob['pathname']
        if (
            entry is None
            or not path.is_file()
            or path.stat().st_size != blob['size']
            or hashlib.sha256(path.read_bytes()).hexdigest() != entry['sha256']
        ):
            missing.append(blob['pathname'])

    return missing


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--dry-run', action='store_true', help='list and back up only')
    mode.add_argument('--apply', action='store_true', help='back up, then delete')
    args = parser.parse_args()

    blobs = [
        blob for prefix in prefixes(RETIRED_ARTICLES) for blob in list_blobs(prefix)
    ]
    for blob in blobs:
        print(f'  {blob["pathname"]}  {blob["size"] / 1024:.0f} KiB')
    print(f'{len(blobs)} images under {len(RETIRED_ARTICLES)} retired slugs')

    if not blobs:
        return 0

    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}
    manifest |= back_up(blobs, BACKUP_DIR)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(manifest, indent=2))
    print(f'backed up to {BACKUP_DIR}')

    used = still_used(blobs, ContentImages().usage())
    for url, owners in used.items():
        print(f'  still used by {", ".join(owners)}: {url}')

    if args.dry_run:
        print('dry run, nothing deleted')
        return 0

    if used:
        print('aborting: some images are still used, nothing deleted')
        return 1

    missing = unbacked(blobs, manifest, BACKUP_DIR)
    if missing:
        print(f'aborting: no matching backup for {missing}, nothing deleted')
        return 1

    delete_blobs([blob['url'] for blob in blobs])
    print(f'deleted {len(blobs)} images from Blob')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    finally:
        get_pool().close()
