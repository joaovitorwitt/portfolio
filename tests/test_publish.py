import io
from datetime import UTC, date, datetime, time

import pytest
from PIL import Image

from website import publish
from website.markdown import render
from website.publish import PublishDate, StoredImage, Upload

BLOB = 'https://store1.public.blob.vercel-storage.com'

# The header of a real article in joaovitorwitt/articles.
ARTICLE = """---
titulo: "Axiomas da aritmética"
descricao: 'Os conjuntos numéricos, do zero aos reais.'
serie: matematica-basica
ordem: 1
tags: [Matematica, matematica-basica, "Axiomas"]
data: "2026-11-02"
status: rascunho
---

## Introdução

Texto com uma fórmula $a/b$.

![Conjuntos](<imagens/Conjuntos Numéricos.png> "Os conjuntos")
"""


def image_bytes(kind='PNG', size=(40, 20)) -> bytes:
    buffer = io.BytesIO()
    Image.new('RGB', size, 'white').save(buffer, kind)
    return buffer.getvalue()


def test_front_matter_reads_every_field_as_text():
    fields = publish.front_matter(ARTICLE)

    assert publish.field_text(fields, 'titulo') == 'Axiomas da aritmética'
    assert publish.field_text(fields, 'descricao') == (
        'Os conjuntos numéricos, do zero aos reais.'
    )
    assert publish.field_text(fields, 'status') == 'rascunho'
    assert fields['ordem'] == '1'


def test_no_front_matter_gives_no_fields():
    assert publish.front_matter('## Just text\n\n---\n\nmore') == {}


def test_body_without_front_matter_keeps_the_text():
    body = publish.body_without_front_matter(ARTICLE)

    assert body.startswith('\n## Introdução')
    assert 'titulo' not in body


@pytest.mark.parametrize(
    ('value', 'expected'),
    [
        (
            '[Matematica, matematica-basica, "Axiomas"]',
            ['matematica', 'matematica-basica', 'axiomas'],
        ),
        ('Physics, physics,  Computer   Science ', ['physics', 'computer science']),
        ('[]', []),
        ('', []),
    ],
)
def test_tags_are_lowercase_without_repeats(value, expected):
    assert publish.parse_tags(value) == expected


def test_serie_and_ordem_place_an_article_in_a_series():
    fields = publish.front_matter('---\nserie: "Fisica-Basica"\nordem: 2\n---\n')

    assert publish.parse_series(fields) == (
        publish.SeriesPlace('fisica-basica', 2),
        [],
    )


@pytest.mark.parametrize('front', ['', 'serie: ""\nordem: \n', 'tags: [x]\n'])
def test_no_serie_and_no_ordem_is_no_series(front):
    fields = publish.front_matter(f'---\n{front}---\n')

    assert publish.parse_series(fields) == (publish.SeriesPlace(None, None), [])


@pytest.mark.parametrize(
    ('front', 'message'),
    [
        ('serie: computacao\nordem: dois', 'ordem: dois is not a whole number'),
        ('serie: computacao\nordem: 1.5', 'ordem: 1.5 is not a whole number'),
        ('serie: computacao\nordem: 0', 'ordem: 0 is not a whole number'),
        ('serie: computacao\nordem: -1', 'ordem: -1 is not a whole number'),
        ('serie: computacao\nordem: ²', 'ordem: ² is not a whole number'),
        ('serie: computacao', 'serie: computacao but no ordem'),
        ('ordem: 2', 'ordem: 2 but no serie'),
        ('serie: Física Básica\nordem: 1', 'lowercase letters, digits and dashes'),
    ],
)
def test_a_bad_series_place_is_an_error(front, message):
    place, errors = publish.parse_series(publish.front_matter(f'---\n{front}\n---\n'))

    assert place == publish.SeriesPlace(None, None)
    assert any(message in error for error in errors)


VIDEO_ID = 'dQw4w9WgXcQ'


@pytest.mark.parametrize(
    'url',
    [
        f'https://www.youtube.com/watch?v={VIDEO_ID}',
        f'https://youtube.com/watch?v={VIDEO_ID}',
        f'http://m.youtube.com/watch?v={VIDEO_ID}',
        f'https://www.youtube.com/watch?v={VIDEO_ID}&t=42s',
        f'https://www.youtube.com/watch?feature=share&v={VIDEO_ID}',
        f'https://youtu.be/{VIDEO_ID}',
        f'https://youtu.be/{VIDEO_ID}?si=abc123',
        f'https://www.youtube.com/shorts/{VIDEO_ID}',
        f'https://youtube.com/shorts/{VIDEO_ID}/',
        f'  https://youtu.be/{VIDEO_ID}  ',
    ],
)
def test_every_accepted_youtube_link_gives_the_id(url):
    assert publish.youtube_id(url) == VIDEO_ID


@pytest.mark.parametrize(
    'url',
    [
        '',
        VIDEO_ID,
        f'youtu.be/{VIDEO_ID}',
        f'ftp://youtu.be/{VIDEO_ID}',
        f'javascript:alert(1)//youtu.be/{VIDEO_ID}',
        f'https://vimeo.com/{VIDEO_ID}',
        f'https://www.youtube.com.evil.example/watch?v={VIDEO_ID}',
        f'https://notyoutube.com/watch?v={VIDEO_ID}',
        f'https://evil.example/?u=https://youtu.be/{VIDEO_ID}',
        f'https://user@youtu.be/{VIDEO_ID}',
        f'https://youtu.be:8080/{VIDEO_ID}',
        'https://www.youtube.com/playlist?list=PL1234567890',
        'https://www.youtube.com/@joaovitorwitt',
        f'https://www.youtube.com/embed/{VIDEO_ID}',
        f'https://www.youtube.com/watch?v={VIDEO_ID}&v=aaaaaaaaaaa',
        'https://www.youtube.com/watch?v=short',
        f'https://www.youtube.com/watch?v={VIDEO_ID}x',
        'https://youtu.be/dQw4w9WgXc"',
        'https://youtu.be/dQw4w9WgXc%22',
        f'https://youtu.be/{VIDEO_ID}/extra',
        f'https://www.youtube.com/shorts/{VIDEO_ID}/extra',
        'https://www.youtube.com/watch?v=dQw4w9WgXc<',
    ],
)
def test_other_links_have_no_youtube_id(url):
    assert publish.youtube_id(url) is None


def test_the_video_is_stored_as_a_canonical_watch_link():
    fields = publish.front_matter(f'---\nvideo: "https://youtu.be/{VIDEO_ID}"\n---\n')

    assert publish.parse_video(fields) == (
        f'https://www.youtube.com/watch?v={VIDEO_ID}',
        [],
    )


@pytest.mark.parametrize('front', ['', 'video: ""\n', 'video:\n'])
def test_no_video_is_none(front):
    fields = publish.front_matter(f'---\n{front}---\n')

    assert publish.parse_video(fields) == (None, [])


def test_a_link_that_is_not_a_video_is_an_error():
    fields = publish.front_matter('---\nvideo: https://vimeo.com/123\n---\n')

    assert publish.parse_video(fields) == (
        None,
        ['video: https://vimeo.com/123 is not a link to a YouTube video.'],
    )


def test_dates_parse_with_or_without_quotes():
    assert publish.parse_date('"2026-11-02"') == PublishDate(date(2026, 11, 2))
    assert publish.parse_date('2026-11-02') == PublishDate(date(2026, 11, 2))
    assert publish.parse_date('""') is None
    assert publish.parse_date('2 de novembro') is None


@pytest.mark.parametrize(
    'value',
    [
        '2026-12-20 18:00',
        '"2026-12-20 18:00"',
        '2026-12-20T18:00',
        '2026-12-20T18:00:59',
    ],
)
def test_dates_may_carry_a_time(value):
    assert publish.parse_date(value) == PublishDate(date(2026, 12, 20), time(18, 0))


def test_a_time_with_an_offset_is_read_in_brasilia():
    assert publish.parse_date('2026-12-20T21:00+00:00') == PublishDate(
        date(2026, 12, 20), time(18, 0)
    )


@pytest.mark.parametrize('value', ['2026-12-20 25:00', '2026-02-30', '2026-12-20 18h'])
def test_impossible_dates_are_refused(value):
    assert publish.parse_date(value) is None


# 07:00 in Brasília, two hours before a date-only article would go out.
EARLY = datetime(2026, 12, 6, 10, tzinfo=UTC)


def test_a_time_is_brasilia_time():
    when = PublishDate(date(2026, 12, 20), time(22, 30))
    assert publish.publish_datetime(when, EARLY) == datetime(
        2026, 12, 21, 1, 30, tzinfo=UTC
    )


def test_a_future_day_alone_goes_out_at_midday_utc():
    when = PublishDate(date(2026, 12, 7))
    assert publish.publish_datetime(when, EARLY) == datetime(
        2026, 12, 7, 12, tzinfo=UTC
    )


def test_a_past_day_alone_is_midday_utc():
    when = PublishDate(date(2026, 11, 2))
    assert publish.publish_datetime(when, EARLY) == datetime(
        2026, 11, 2, 12, tzinfo=UTC
    )


def test_today_alone_before_midday_utc_is_now_not_later():
    when = PublishDate(date(2026, 12, 6))
    assert publish.publish_datetime(when, EARLY) == EARLY


def test_today_alone_after_midday_utc_is_midday():
    later = datetime(2026, 12, 6, 18, tzinfo=UTC)
    when = PublishDate(date(2026, 12, 6))
    assert publish.publish_datetime(when, later) == datetime(
        2026, 12, 6, 12, tzinfo=UTC
    )


def test_today_is_the_day_in_brasilia():
    # 22:00 on the 6th in Brasília is already the 7th in UTC, and the 7th is
    # still ahead in Brasília: it goes out the next morning.
    late = datetime(2026, 12, 7, 1, tzinfo=UTC)
    when = PublishDate(date(2026, 12, 7))
    assert publish.publish_datetime(when, late) == datetime(2026, 12, 7, 12, tzinfo=UTC)


def test_same_publish_date_compares_to_the_minute_or_the_day():
    stored = datetime(2026, 12, 20, 21, 0, 41, tzinfo=UTC)  # 18:00:41 in Brasília

    assert publish.same_publish_date(PublishDate(date(2026, 12, 20), time(18)), stored)
    assert publish.same_publish_date(PublishDate(date(2026, 12, 20)), stored)
    assert not publish.same_publish_date(
        PublishDate(date(2026, 12, 20), time(18, 1)), stored
    )
    assert not publish.same_publish_date(PublishDate(date(2026, 12, 21)), stored)


def test_form_datetime_is_brasilia_to_the_minute():
    stored = datetime(2026, 12, 21, 1, 30, 12, tzinfo=UTC)
    assert publish.form_datetime(stored) == '2026-12-20T22:30'


def test_format_publish_time():
    stored = datetime(2026, 12, 21, 1, 30, tzinfo=UTC)
    assert publish.format_publish_time(stored) == '20 Dec 2026 at 22:30'


@pytest.mark.parametrize(
    ('text', 'slug'),
    [
        ('Axiomas da aritmética', 'axiomas-da-aritmetica'),
        ('Introdução à Física: parte 2!', 'introducao-a-fisica-parte-2'),
        ('  --  ', ''),
    ],
)
def test_slugify(text, slug):
    assert publish.slugify(text) == slug
    assert slug == '' or publish.SLUG.match(slug)


@pytest.mark.parametrize(
    ('name', 'key'),
    [
        ('imagens/Conjuntos Numéricos.png', 'conjuntos-numericos.png'),
        ('imagens/Conjuntos%20Num%C3%A9ricos.png', 'conjuntos-numericos.png'),
        ('Figura 1.PNG', 'figura-1.png'),
        ('../x/foto.jpeg', 'foto.jpeg'),
    ],
)
def test_image_key_matches_files_to_references(name, key):
    assert publish.image_key(name) == key


@pytest.mark.parametrize(
    ('kind', 'content_type'),
    [
        ('PNG', 'image/png'),
        ('JPEG', 'image/jpeg'),
        ('WEBP', 'image/webp'),
        ('GIF', 'image/gif'),
    ],
)
def test_inspect_image_reads_type_and_size_from_the_bytes(kind, content_type):
    upload = Upload('named-wrong.txt', image_bytes(kind))

    assert publish.inspect_image(upload) == (content_type, 40, 20)


def test_a_renamed_text_file_is_not_an_image():
    with pytest.raises(
        publish.ImageError, match='evil.png is not a PNG, JPEG, WebP, GIF or SVG image'
    ):
        publish.inspect_image(Upload('evil.png', b'<script>alert(1)</script>'))


def test_other_image_formats_are_refused():
    with pytest.raises(publish.ImageError, match='BMP'):
        publish.inspect_image(Upload('old.bmp', image_bytes('BMP')))


def svg(attrs='viewBox="0 0 640 360"', body='<rect width="10" height="10"/>'):
    return Upload(
        'figura.svg',
        f'<svg xmlns="http://www.w3.org/2000/svg" {attrs}>{body}</svg>'.encode(),
    )


@pytest.mark.parametrize(
    ('attrs', 'size'),
    [
        ('viewBox="0 0 640 360"', (640, 360)),
        ('viewBox="0,0,640,120.4"', (640, 120)),
        ('width="320" height="180" viewBox="0 0 640 360"', (320, 180)),
        ('width="320px" viewBox="0 0 640 360"', (320, 180)),
        ('height="90" viewBox="0 0 640 360"', (160, 90)),
        ('width="100%" height="100%" viewBox="0 0 640 360"', (640, 360)),
        ('width="1in" height="2.54cm"', (96, 96)),
        ('width="300" height="150"', (300, 150)),
    ],
)
def test_svg_size_comes_from_width_height_or_viewbox(attrs, size):
    assert publish.inspect_image(svg(attrs)) == ('image/svg+xml', *size)


def test_svg_with_an_xml_declaration_comment_and_bom():
    data = (
        b'\xef\xbb\xbf<?xml version="1.0" encoding="UTF-8"?>\n<!-- made by hand -->\n'
        b'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" '
        b'"http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">\n'
        b'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
        b' viewBox="0 0 64 32"><defs><path id="p" d="M0 0h1"/></defs>'
        b'<use xlink:href="#p"/></svg>'
    )

    assert publish.inspect_image(Upload('m.svg', data)) == ('image/svg+xml', 64, 32)


def test_the_real_article_svgs_are_accepted():
    data = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 120" '
        'font-family="Georgia, \'Times New Roman\', serif" role="img" '
        'aria-labelledby="t"><title id="t">Reta numérica</title>'
        '<defs><marker id="seta" viewBox="0 0 10 10" refX="9" refY="5">'
        '<path d="M0,0 L10,5 L0,10 z"/></marker></defs>'
        '<line x1="2" y1="60" x2="638" y2="60" marker-end="url(#seta)"/>'
        '<text x="220" y="90">0</text></svg>'
    ).encode()

    assert publish.inspect_image(Upload('reta-numerica.svg', data)) == (
        'image/svg+xml',
        640,
        120,
    )


@pytest.mark.parametrize(
    ('upload', 'message'),
    [
        (svg(body='<script>alert(1)</script>'), 'contains a <script>'),
        (
            svg(body='<foreignObject><div/></foreignObject>'),
            'contains a <foreignobject>',
        ),
        (svg(body='<rect onclick="alert(1)"/>'), 'event handler'),
        (svg('viewBox="0 0 1 1" onload="alert(1)"'), 'event handler'),
        (svg(body='<a href="javascript:alert(1)"><rect/></a>'), 'may only link inside'),
        (
            svg(
                'xmlns:x="http://www.w3.org/1999/xlink" viewBox="0 0 1 1"',
                '<image x:href="https://evil.example/a.png"/>',
            ),
            'may only link inside',
        ),
        (svg(attrs=''), 'has no width and height or viewBox'),
        (svg('width="100%"'), 'has no width and height or viewBox'),
        (
            Upload(
                'bomb.svg',
                b'<?xml version="1.0"?><!DOCTYPE svg [<!ENTITY a "aaaa">]>'
                b'<svg xmlns="http://www.w3.org/2000/svg">&a;</svg>',
            ),
            'declares XML entities',
        ),
    ],
)
def test_unsafe_or_sizeless_svgs_are_refused(upload, message):
    with pytest.raises(publish.ImageError, match=message):
        publish.inspect_image(upload)


@pytest.mark.parametrize(
    'data',
    [
        b'<svg><rect/></svg>',
        b'<html xmlns="http://www.w3.org/2000/svg"></html>',
        b'<svg xmlns="http://www.w3.org/2000/svg"',
    ],
)
def test_xml_that_is_not_a_proper_svg_is_not_an_image(data):
    with pytest.raises(
        publish.ImageError, match='is not a PNG, JPEG, WebP, GIF or SVG'
    ):
        publish.inspect_image(Upload('x.svg', data))


def test_blob_pathname_keeps_the_name_and_adds_the_content_hash():
    upload = Upload('Figura 1.PNG', b'bytes')

    path = publish.blob_pathname('axiomas', upload)

    assert path.startswith('images/article/axiomas/figura-1-')
    assert path.endswith('.png')
    assert path == publish.blob_pathname('axiomas', Upload('figura 1.png', b'bytes'))
    assert path != publish.blob_pathname('axiomas', Upload('Figura 1.PNG', b'other'))


def test_store_image_uploads_with_the_detected_type():
    calls = []

    def uploader(pathname, _data, content_type):
        calls.append((pathname, content_type))
        return f'{BLOB}/{pathname}'

    stored = publish.store_image(Upload('a.png', image_bytes()), 'slug', uploader)

    assert calls[0][1] == 'image/png'
    assert stored == StoredImage(f'{BLOB}/{calls[0][0]}', 40, 20)


def test_referenced_images_lists_relative_paths_once():
    markdown = (
        '![a](imagens/a.png) ![a again](imagens/a.png)\n'
        '![web](https://example.com/b.png) ![root](/img/c.png)\n'
        '![d](imagens/d.webp "Caption"){.wide}\n'
    )

    assert publish.referenced_images(markdown) == ['imagens/a.png', 'imagens/d.webp']


def test_link_images_points_references_at_blob_with_their_size():
    image = StoredImage(
        f'{BLOB}/images/article/axiomas/conjuntos-numericos-0123456789ab.png', 800, 600
    )

    body, missing = publish.link_images(ARTICLE, {'conjuntos-numericos.png': image})

    assert f'![Conjuntos]({image.url} "Os conjuntos"){{width=800 height=600}}' in body
    assert missing == []
    html = render(body).html
    assert 'width="800" height="600"' in html
    assert '<figcaption>Os conjuntos</figcaption>' in html


def test_link_images_reports_what_is_missing_and_leaves_it():
    markdown = '![a](imagens/a.png)\n\n![b](imagens/b.png)\n'
    image = StoredImage(f'{BLOB}/a.png', 1, 1)

    body, missing = publish.link_images(markdown, {'a.png': image})

    assert '![b](imagens/b.png)' in body
    assert missing == ['imagens/b.png']


def test_link_images_keeps_the_authors_attributes_and_absolute_urls():
    markdown = '![a](imagens/a.png){width=300}\n\n![w](https://example.com/w.png)\n'
    image = StoredImage(f'{BLOB}/a.png', 800, 600)

    body, _ = publish.link_images(markdown, {'a.png': image})

    assert f'![a]({BLOB}/a.png){{width=300}}' in body
    assert '![w](https://example.com/w.png)' in body


def test_stored_images_reads_back_what_link_images_wrote():
    url = f'{BLOB}/images/article/axiomas/conjuntos-numericos-0123456789ab.png'
    body, _ = publish.link_images(
        ARTICLE, {'conjuntos-numericos.png': StoredImage(url, 800, 600)}
    )

    assert publish.stored_images(body) == {
        'conjuntos-numericos.png': StoredImage(url, 800, 600)
    }


def test_stored_images_ignores_images_it_did_not_upload():
    markdown = (
        '![x](https://example.com/x-0123456789ab.png){width=1 height=1}\n'
        f'![y]({BLOB}/images/article/s/y-0123456789ab.png)\n'
    )

    assert publish.stored_images(markdown) == {}


def test_rendered_fields_are_the_whole_render():
    fields = publish.rendered_fields(ARTICLE)
    result = render(ARTICLE)

    assert fields == {
        'body_md': ARTICLE,
        'body_html': result.html,
        'has_math': True,
        'toc': result.toc,
        'word_count': result.word_count,
        'body_text': result.text,
    }
    assert 'titulo' not in fields['body_html']


def test_newlines_are_normalised():
    assert publish.normalise_newlines('a\r\nb\rc\n') == 'a\nb\nc\n'
