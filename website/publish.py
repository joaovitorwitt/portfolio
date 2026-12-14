"""
Turns an uploaded artigo.md and its images into what an article row stores.

Articles are written in the joaovitorwitt/articles repository, one folder each,
with front matter (titulo, descricao, tags, data, status) and images in
imagens/. Each image the Markdown references by a relative path is uploaded to
Vercel Blob and the reference is pointed at it, with its size, so the page can
reserve the space and build a srcset.

The Blob path keeps the file's name: images/article/<slug>/<name>-<sha>.<ext>.
That's how a later edit, given a new artigo.md that still says imagens/x.png,
finds the x.png uploaded before without needing it again.
"""

import hashlib
import io
import posixpath
import re
import unicodedata
import xml.etree.ElementTree as ElementTree
from collections.abc import Iterable
from datetime import UTC, date, datetime, time
from typing import NamedTuple
from urllib.parse import parse_qs, unquote, urlsplit

from PIL import Image, UnidentifiedImageError

import settings
from website.markdown import MATH_ERROR_CLASS, render

FRONT_MATTER = re.compile(r'\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)', re.S)
_FIELD = re.compile(r'^([A-Za-z_]\w*)\s*:\s*(.*)$')

SLUG = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')

# The status an article has in the articles repository once its review is done.
READY_STATUS = 'pronto'

# Search engines cut meta descriptions at about this length.
DESCRIPTION_LIMIT = 160

# Detected from the file's first bytes by Pillow, never from its extension.
IMAGE_TYPES = {
    'PNG': 'image/png',
    'JPEG': 'image/jpeg',
    'WEBP': 'image/webp',
    'GIF': 'image/gif',
}
SVG_TYPE = 'image/svg+xml'

_SVG_NS = '{http://www.w3.org/2000/svg}'
_XLINK_HREF = '{http://www.w3.org/1999/xlink}href'

# Anything that could run code if the file were opened on its own, rather than
# through an <img>, where browsers never run an SVG's scripts.
_SVG_UNSAFE_TAGS = {'script', 'foreignobject', 'iframe', 'embed', 'object'}

# CSS units in pixels, so width="10cm" still gives a size.
_SVG_UNITS = {
    '': 1,
    'px': 1,
    'pt': 4 / 3,
    'pc': 16,
    'in': 96,
    'cm': 96 / 2.54,
    'mm': 96 / 25.4,
}
_SVG_LENGTH = re.compile(r'^\s*([0-9]*\.?[0-9]+(?:e[+-]?[0-9]+)?)\s*([a-z]*)\s*$', re.I)

# ![alt](path "title"){attrs}. A path with spaces has to be written as <path>
# (or with %20), as in CommonMark.
IMAGE_REF = re.compile(
    r'(?P<open>!\[[^\]]*\]\()\s*(?:<(?P<angled>[^>\n]+)>|(?P<bare>[^)\s]+))'
    r'(?P<close>(?:\s+"[^"]*")?\s*\))(?P<attrs>\{[^}\n]*\})?'
)

# A Blob URL this module made, and the size written after it.
_STORED_IMAGE = re.compile(
    r'/images/article/[^/]+/(?P<stem>[a-z0-9-]+)-[0-9a-f]{12}\.(?P<ext>[a-z0-9]+)$'
)
_SIZE_ATTRS = re.compile(r'^\{width=(\d+) height=(\d+)\}$')

# Content hashes make each URL immutable, so browsers can keep it for a year.
BLOB_CACHE_MAX_AGE = 31536000


class Upload(NamedTuple):
    filename: str
    data: bytes


def read_uploads(files) -> list[Upload]:
    """The files of a multipart field. An empty file input sends a nameless one."""
    return [Upload(file.filename, file.read()) for file in files if file.filename]


class StoredImage(NamedTuple):
    url: str
    width: int
    height: int


class ImageError(ValueError):
    pass


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
        return value[1:-1]

    return value


def normalise_newlines(text: str) -> str:
    return text.replace('\r\n', '\n').replace('\r', '\n')


def front_matter(markdown: str) -> dict[str, str]:
    """
    The front matter's fields as raw strings, the way the articles repository's
    checagens.py reads them: one `key: value` per line, nothing nested.
    """
    match = FRONT_MATTER.match(markdown)
    if match is None:
        return {}

    fields = {}
    for line in match.group(1).split('\n'):
        field = _FIELD.match(line)
        if field:
            fields[field.group(1)] = field.group(2).strip()

    return fields


def field_text(fields: dict[str, str], name: str) -> str:
    return _unquote(fields.get(name, ''))


def parse_tags(value: str) -> list[str]:
    """
    `[a, "B"]` from front matter or `a, B` from the form, as lowercase tags with
    no repeats: "Physics" and "physics" would otherwise be two chips.
    """
    value = value.strip()
    if value.startswith('[') and value.endswith(']'):
        value = value[1:-1]

    tags = []
    for part in value.split(','):
        tag = ' '.join(_unquote(part).split()).lower()
        if tag and tag not in tags:
            tags.append(tag)

    return tags


class SeriesPlace(NamedTuple):
    series: str | None = None
    order: int | None = None


def parse_series(fields: dict[str, str]) -> tuple[SeriesPlace, list[str]]:
    """
    `serie` and `ordem` from front matter, and the errors in them. Both empty,
    as the articles repository's template leaves them, means no series.
    """
    series = field_text(fields, 'serie').strip().lower()
    order_text = field_text(fields, 'ordem').strip()
    if not series and not order_text:
        return SeriesPlace(), []

    errors = []
    order = None
    if not series:
        errors.append(f'The front matter has ordem: {order_text} but no serie.')
    elif not SLUG.match(series):
        errors.append(
            f'The series "{series}" may only have lowercase letters, digits and dashes.'
        )

    if not order_text:
        errors.append(f'The front matter has serie: {series} but no ordem.')
    elif not order_text.isascii() or not order_text.isdigit() or int(order_text) < 1:
        errors.append(f'ordem: {order_text} is not a whole number from 1 up.')
    else:
        order = int(order_text)

    if errors:
        return SeriesPlace(), errors

    return SeriesPlace(series, order), []


YOUTUBE_ID = re.compile(r'[A-Za-z0-9_-]{11}')
YOUTUBE_WATCH = 'https://www.youtube.com/watch?v='
# The thumbnail shown before the click, and the player loaded after it. The
# Content Security Policy in website/security.py allows these two hosts.
YOUTUBE_THUMBNAIL = 'https://i.ytimg.com/vi/{}/hqdefault.jpg'
YOUTUBE_EMBED = 'https://www.youtube-nocookie.com/embed/{}?autoplay=1'
_YOUTUBE_HOSTS = {'youtube.com', 'www.youtube.com', 'm.youtube.com'}


def youtube_id(url: str) -> str | None:
    """
    The video id of a youtube.com/watch?v=, youtu.be/ or youtube.com/shorts/
    link, or None for anything else: another site, a playlist, a channel or an
    id that isn't exactly 11 letters, digits, dashes and underscores.
    """
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if parts.scheme not in ('http', 'https') or parts.port or parts.username:
        return None

    host = (parts.hostname or '').lower()
    path = parts.path.rstrip('/')
    if host == 'youtu.be':
        candidate = path.removeprefix('/')
    elif host in _YOUTUBE_HOSTS and path == '/watch':
        values = parse_qs(parts.query).get('v', [])
        candidate = values[0] if len(values) == 1 else ''
    elif host in _YOUTUBE_HOSTS and path.startswith('/shorts/'):
        candidate = path.removeprefix('/shorts/')
    else:
        return None

    return candidate if YOUTUBE_ID.fullmatch(candidate) else None


def parse_video(fields: dict[str, str]) -> tuple[str | None, list[str]]:
    """
    The `video` front matter field as https://www.youtube.com/watch?v=<id>, and
    the errors in it. Empty means no video.
    """
    value = field_text(fields, 'video').strip()
    if not value:
        return None, []

    video_id = youtube_id(value)
    if video_id is None:
        return None, [f'video: {value} is not a link to a YouTube video.']

    return YOUTUBE_WATCH + video_id, []


class PublishDate(NamedTuple):
    day: date
    # Brasília time, to the minute. None when only the day was given.
    at: time | None = None


def parse_date(value: str) -> PublishDate | None:
    """
    '2026-12-20', or with a time in Brasília: '2026-12-20 18:00' from front
    matter, '2026-12-20T18:00' from the form.
    """
    text = _unquote(value)
    try:
        return PublishDate(date.fromisoformat(text))
    except ValueError:
        pass

    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None

    if moment.tzinfo is not None:
        moment = moment.astimezone(settings.SITE_TIMEZONE)

    return PublishDate(moment.date(), moment.time().replace(second=0, microsecond=0))


def publish_datetime(when: PublishDate, now: datetime) -> datetime:
    """
    When the article goes live, in UTC. A time is read in Brasília. A day alone
    is midday UTC (09:00 in Brasília, the same date in Europe) when it's still
    ahead, and never later than now when it's today or earlier: saving with
    today's date before 09:00 publishes at once instead of scheduling it.
    """
    if when.at is not None:
        local = datetime.combine(when.day, when.at, settings.SITE_TIMEZONE)
        return local.astimezone(UTC)

    midday = datetime.combine(when.day, time(12), UTC)
    if when.day > now.astimezone(settings.SITE_TIMEZONE).date():
        return midday

    return min(midday, now.replace(microsecond=0))


def same_publish_date(when: PublishDate, published: datetime) -> bool:
    """
    Whether `when` names the stored time, to the minute, or its day when no time
    is given. Re-saving then keeps the exact time, and with it the order.
    """
    local = published.astimezone(settings.SITE_TIMEZONE)
    if when.at is None:
        return local.date() == when.day

    return (local.date(), local.time().replace(second=0, microsecond=0)) == when


def form_datetime(value: datetime) -> str:
    """'2026-12-20T18:00' in Brasília, what <input type="datetime-local"> takes."""
    return value.astimezone(settings.SITE_TIMEZONE).strftime('%Y-%m-%dT%H:%M')


def format_publish_time(value: datetime) -> str:
    """'20 Dec 2026 at 18:00' in Brasília, for the admin."""
    local = value.astimezone(settings.SITE_TIMEZONE)
    return f'{local.day} {local:%b %Y} at {local:%H:%M}'


def slugify(text: str) -> str:
    """'Introdução à Física' -> 'introducao-a-fisica'"""
    ascii_text = (
        unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('ascii')
    )
    return re.sub(r'[^a-z0-9]+', '-', ascii_text.lower()).strip('-')


def image_key(filename: str) -> str:
    """How a file is matched to a reference: 'Figura 1.PNG' -> 'figura-1.png'."""
    stem, _, ext = posixpath.basename(unquote(filename)).rpartition('.')
    return f'{slugify(stem) or "image"}.{ext.lower()}'


def _svg_length(value: str | None) -> float | None:
    """'640', '12.5px' or '10cm' in pixels; None for '100%', 'auto' or nothing."""
    match = _SVG_LENGTH.match(value or '')
    if match is None or match.group(2).lower() not in _SVG_UNITS:
        return None

    length = float(match.group(1)) * _SVG_UNITS[match.group(2).lower()]
    return length if length > 0 else None


def _svg_size(root: ElementTree.Element) -> tuple[int, int] | None:
    """
    The size the SVG asks for: width and height, or the viewBox's when they're
    missing or relative. One of the two plus a viewBox keeps its proportions.
    """
    width = _svg_length(root.get('width'))
    height = _svg_length(root.get('height'))

    box = re.split(r'[\s,]+', (root.get('viewBox') or '').strip())
    try:
        box_width, box_height = (
            (float(box[2]), float(box[3])) if len(box) == 4 else (0, 0)
        )
    except ValueError:
        box_width = box_height = 0

    if box_width > 0 and box_height > 0:
        if width and not height:
            height = width * box_height / box_width
        elif height and not width:
            width = height * box_width / box_height
        elif not width and not height:
            width, height = box_width, box_height

    if not width or not height:
        return None

    return max(1, round(width)), max(1, round(height))


def _inspect_svg(upload: Upload) -> tuple[str, int, int] | None:
    """
    (content type, width, height) for an SVG, None if the bytes aren't one,
    or ImageError if it is one this site won't serve.
    """
    head = upload.data[:1024].removeprefix(b'\xef\xbb\xbf').lstrip().lower()
    if not head.startswith((b'<?xml', b'<svg', b'<!--', b'<!doctype svg')):
        return None

    # Entities are how an XML file grows a billion times over while parsing.
    if b'<!entity' in upload.data.lower():
        raise ImageError(
            f'{upload.filename} declares XML entities, which is not allowed'
        )

    try:
        root = ElementTree.fromstring(upload.data)
    except ElementTree.ParseError:
        return None

    if root.tag != f'{_SVG_NS}svg':
        return None

    for element in root.iter():
        tag = element.tag.rpartition('}')[2].lower()
        if tag in _SVG_UNSAFE_TAGS:
            raise ImageError(
                f'{upload.filename} contains a <{tag}>, which is not allowed'
            )

        for name, value in element.attrib.items():
            if name.rpartition('}')[2].lower().startswith('on'):
                raise ImageError(
                    f'{upload.filename} has an event handler ({name}), which is not allowed'
                )
            if (name in ('href', _XLINK_HREF)) and not value.strip().startswith(
                ('#', 'data:image/')
            ):
                raise ImageError(
                    f'{upload.filename} links to {value!r}; an SVG may only link '
                    'inside itself'
                )

    size = _svg_size(root)
    if size is None:
        raise ImageError(f'{upload.filename} has no width and height or viewBox')

    return SVG_TYPE, *size


def inspect_image(upload: Upload) -> tuple[str, int, int]:
    """(content type, width, height), or ImageError if it isn't a known image."""
    svg = _inspect_svg(upload)
    if svg is not None:
        return svg

    try:
        with Image.open(io.BytesIO(upload.data)) as image:
            kind = image.format
            width, height = image.size
            image.verify()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as error:
        raise ImageError(
            f'{upload.filename} is not a PNG, JPEG, WebP, GIF or SVG image'
        ) from error

    if kind not in IMAGE_TYPES:
        raise ImageError(
            f'{upload.filename} is {kind}; use PNG, JPEG, WebP, GIF or SVG instead'
        )

    return IMAGE_TYPES[kind], width, height


def blob_pathname(slug: str, upload: Upload) -> str:
    stem, _, ext = image_key(upload.filename).rpartition('.')
    digest = hashlib.sha256(upload.data).hexdigest()[:12]
    return f'images/article/{slug}/{stem}-{digest}.{ext}'


def upload_to_blob(pathname: str, data: bytes, content_type: str) -> str:
    """
    Stores a file in Vercel Blob and returns its public URL. The SDK reads
    BLOB_READ_WRITE_TOKEN itself, and is imported here so public pages never
    load it.
    """
    from vercel.blob.sync import put_blob

    # The name holds the content hash, so overwriting can only write the same bytes.
    result = put_blob(
        pathname,
        data,
        access='public',
        content_type=content_type,
        allow_overwrite=True,
        cache_control_max_age=BLOB_CACHE_MAX_AGE,
    )
    return result.url


def store_image(
    upload: Upload, slug: str, uploader=upload_to_blob, uploaded: Iterable[str] = ()
) -> StoredImage:
    """
    Uploads an image, unless one of the `uploaded` URLs already holds the same
    file: the path has the content hash, so the same path means the same bytes.
    """
    content_type, width, height = inspect_image(upload)
    pathname = blob_pathname(slug, upload)
    for url in uploaded:
        if url.endswith(f'/{pathname}'):
            return StoredImage(url, width, height)

    return StoredImage(uploader(pathname, upload.data, content_type), width, height)


def _ref_path(match: re.Match) -> str:
    return match['angled'] or match['bare']


def _is_relative(path: str) -> bool:
    return not (re.match(r'^[a-z][a-z0-9+.-]*:', path, re.I) or path.startswith('/'))


def referenced_images(markdown: str) -> list[str]:
    """Every relative image path the Markdown uses, in order, without repeats."""
    paths = []
    for match in IMAGE_REF.finditer(markdown):
        path = _ref_path(match)
        if _is_relative(path) and path not in paths:
            paths.append(path)

    return paths


def stored_images(markdown: str) -> dict[str, StoredImage]:
    """
    The images an earlier save already uploaded, by key, read back from their
    URLs and the size written after each one.
    """
    found = {}
    for match in IMAGE_REF.finditer(markdown):
        url = _ref_path(match)
        stored = _STORED_IMAGE.search(url)
        size = _SIZE_ATTRS.match(match['attrs'] or '')
        if stored and size:
            key = f'{stored["stem"]}.{stored["ext"]}'
            found[key] = StoredImage(url, int(size.group(1)), int(size.group(2)))

    return found


def stored_urls(markdown: str) -> list[str]:
    """Every image URL an earlier save wrote, whatever attributes follow it."""
    urls = [_ref_path(match) for match in IMAGE_REF.finditer(markdown)]
    return [url for url in urls if _STORED_IMAGE.search(url)]


def link_images(markdown: str, images: dict[str, StoredImage]) -> tuple[str, list[str]]:
    """
    Points each relative reference with a matching image at its URL and adds
    the size, unless the author wrote attributes of their own. Returns the new
    Markdown and the paths left without an image.
    """
    missing = []

    def replace(match: re.Match) -> str:
        path = _ref_path(match)
        if not _is_relative(path):
            return match.group(0)

        image = images.get(image_key(path))
        if image is None:
            if path not in missing:
                missing.append(path)
            return match.group(0)

        size = match['attrs'] or f'{{width={image.width} height={image.height}}}'
        return f'{match["open"]}{image.url}{match["close"]}{size}'

    return IMAGE_REF.sub(replace, markdown), missing


def rendered_fields(body_md: str) -> dict:
    """The whole render, the same set scripts/render_all.py stores."""
    result = render(body_md)
    return {
        'body_md': body_md,
        'body_html': result.html,
        'has_math': result.has_math,
        'toc': result.toc,
        'word_count': result.word_count,
        'body_text': result.text,
    }


def has_math_errors(body_html: str) -> bool:
    return MATH_ERROR_CLASS in body_html


def body_without_front_matter(markdown: str) -> str:
    return FRONT_MATTER.sub('', markdown, count=1)
