import pytest

from website.markdown import MATH_ERROR_CLASS, clean_html, render


def html_of(markdown: str) -> str:
    return render(markdown).html


def test_paragraphs_and_emphasis():
    assert html_of('Some **bold** and *soft* text.').strip() == (
        '<p>Some <strong>bold</strong> and <em>soft</em> text.</p>'
    )


def test_tables_scroll_in_their_own_box_and_keep_their_alignment():
    html = html_of('| a | b |\n|:--|--:|\n| 1 | 2 |')

    assert html.startswith('<div class="table-scroll"><table>')
    assert '<th style="text-align:left">a</th>' in html
    assert '<td style="text-align:right">2</td>' in html


def test_strikethrough():
    assert '<s>gone</s>' in html_of('~~gone~~')


def test_footnotes():
    html = html_of('A claim[^1].\n\n[^1]: The source.')

    assert '<sup class="footnote-ref"><a href="#fn1" id="fnref1">' in html
    assert '<li id="fn1" class="footnote-item">' in html
    assert 'The source.' in html


def test_front_matter_is_not_shown():
    assert 'ignored' not in html_of('---\ntitle: ignored\n---\n\nBody')


def test_headings_get_ids_and_a_link_to_themselves():
    html = html_of('## Why & When')

    assert '<h2 id="why--when">Why &amp; When<a class="heading-anchor"' in html
    assert 'href="#why--when"' in html
    assert 'aria-label="Link to section: Why &amp; When">#</a></h2>' in html


def test_repeated_headings_get_different_ids():
    toc = render('## Same\n\n## Same').toc

    assert [heading['id'] for heading in toc] == ['same', 'same-1']


def test_toc_lists_h2_and_h3_as_plain_text():
    toc = render(
        '# Title\n\n## With `code` and **bold**\n\n### Sub\n\n#### Too deep'
    ).toc

    assert toc == [
        {
            'level': 2,
            'id': 'with-code-and-bold',
            'text': 'With code and bold',
        },
        {'level': 3, 'id': 'sub', 'text': 'Sub'},
    ]


def test_an_image_alone_becomes_a_figure_outside_any_paragraph():
    html = html_of('![Axes](/img/a.png "The axes"){width=1920 height=1080}')

    assert html.strip() == (
        '<figure><img src="/img/a.png" alt="Axes" width="1920" height="1080" '
        'loading="lazy" decoding="async"><figcaption>The axes</figcaption></figure>'
    )


def test_a_figure_without_a_title_has_no_caption():
    html = html_of('![Axes](/img/a.png)')

    assert html.startswith('<figure><img')
    assert 'figcaption' not in html


def test_an_image_inside_text_stays_inline():
    html = html_of('See ![icon](/img/a.png) here.')

    assert html.startswith('<p>See <img')
    assert 'figure' not in html


def test_captions_are_escaped():
    html = html_of('![a](/img/a.png "<b>not bold</b>")')

    assert '<figcaption>&lt;b&gt;not bold&lt;/b&gt;</figcaption>' in html


def test_quote_with_attribution_moves_the_author_out_of_the_blockquote():
    html = html_of('::: quote\nWise words.\n\n— Someone\n:::')

    assert html.startswith('<figure class="pull-quote"><blockquote>')
    assert '</blockquote>\n<figcaption>— Someone</figcaption>' in html
    assert html.strip().endswith('</figure>')


def test_quote_without_attribution():
    html = html_of('::: quote\nWise words.\n:::')

    assert '<p>Wise words.</p>\n</blockquote></figure>' in html
    assert 'figcaption' not in html


@pytest.mark.parametrize('kind', ['note', 'warning'])
def test_callouts(kind):
    html = html_of(f'::: {kind}\nCareful **now**.\n:::')

    assert f'<aside class="callout callout-{kind}">' in html
    assert '<strong>now</strong>' in html


def test_code_is_highlighted_with_classes_and_no_inline_colours():
    html = html_of('```python\ndef f(): pass\n```')

    assert '<pre class="highlight"><code class="language-python">' in html
    assert '<span class="k">def</span>' in html
    assert 'style=' not in html


def test_code_in_an_unknown_language_is_still_escaped():
    html = html_of('```nosuchlanguage\n<b>hi</b>\n```')

    assert '&lt;b&gt;hi&lt;/b&gt;' in html


def test_external_links_open_in_a_new_tab_and_internal_ones_do_not():
    html = html_of('[out](https://example.com) and [in](/articles/x)')

    assert (
        '<a href="https://example.com" target="_blank" rel="noopener">out</a>' in html
    )
    assert '<a href="/articles/x">in</a>' in html


def test_block_and_inline_math_become_mathml():
    result = render('Inline $x_1$ here.\n\n$$ { \\frac{a}{b} } $$')

    assert '<span class="math inline"><math' in result.html
    assert 'display="inline"' in result.html
    assert 'display="block"' in result.html
    assert '<mfrac>' in result.html
    assert result.has_math


def test_capital_greek_is_upright_and_latin_is_not():
    html = html_of('$$ \\Delta x $$')

    assert '<mi mathvariant="normal">Δ</mi><mi>x</mi>' in html


def test_a_decimal_comma_is_part_of_the_number():
    assert '<mn>9,8</mn>' in html_of('$$ 9{,}8 $$')


def test_a_decimal_keeps_its_thin_space():
    html = html_of('$$ 1{,}602\\,176 $$')

    assert '<mn>1,602</mn><mspace width="0.167em"></mspace><mn>176</mn>' in html


def test_every_comma_of_a_number_is_joined():
    assert '<mn>1,2,3</mn>' in html_of('$$ 1{,}2{,}3 $$')


@pytest.mark.parametrize(
    ('tex', 'expected'),
    [
        ('3{,}0^2', '<msup><mn>3,0</mn><mn>2</mn></msup>'),
        ('3{,}0_1', '<msub><mn>3,0</mn><mn>1</mn></msub>'),
        ('3{,}0_1^2', '<msubsup><mn>3,0</mn><mn>1</mn><mn>2</mn></msubsup>'),
    ],
)
def test_a_decimal_with_a_script_is_the_base_of_it(tex, expected):
    html = html_of(f'$$ {tex} $$')

    assert expected in html
    assert '<mo>,</mo>' not in html


def test_a_repeating_decimal_still_renders():
    html = html_of('$$ 0{,}0\\overline{0011} $$')

    assert '<mn>0,0</mn><mover>' in html
    assert '<mn>0011</mn>' in html


def test_a_comma_between_arguments_stays_an_operator():
    assert '<mn>1</mn><mo>,</mo><mn>2</mn>' in html_of('$$ f(1, 2) $$')


def test_hline_marks_the_row_below_it():
    html = html_of(
        '$$ \\begin{array}{r} 101 \\\\ +011 \\\\ \\hline 1000 \\end{array} $$'
    )

    assert 'rowlines' not in html
    assert html.count('<mtr class="ruled">') == 1
    assert '<mtr class="ruled"><mtd><mn>1000</mn>' in html


def test_hdashline_marks_its_row_dashed():
    html = html_of('$$ \\begin{array}{c} a \\\\ \\hdashline b \\end{array} $$')

    assert '<mtr class="ruled dashed"><mtd><mi>b</mi>' in html


def test_a_rule_after_the_last_row_marks_nothing():
    html = html_of('$$ \\begin{array}{c} a \\\\ b \\\\ \\hline \\end{array} $$')

    assert 'class=' not in html.split('<math')[1]


def test_an_array_without_hline_has_no_class():
    html = html_of('$$ \\begin{cases} x & a \\\\ y & b \\end{cases} $$')

    assert '<mtr>' in html
    assert 'class=' not in html.split('<math')[1]


def test_nested_tables_keep_their_own_rules():
    html = html_of(
        '$$ \\begin{array}{c} \\begin{array}{c} a \\\\ \\hline b \\end{array}'
        ' \\\\ c \\\\ d \\end{array} $$'
    )

    rows = html.split('<mtr')[1:]
    assert [row.startswith(' class="ruled"') for row in rows] == [
        False,
        False,
        True,
        False,
        False,
    ]


def test_sanitiser_keeps_only_the_rule_class_on_table_rows():
    html = clean_html(
        '<math><mtable><mtr class="ruled evil" id="x" style="color:red">'
        '<mtd>1</mtd></mtr></mtable></math>'
    )

    assert '<mtr class="ruled"><mtd>1</mtd></mtr>' in html


def test_text_without_math_says_so():
    assert not render('Just **words**.').has_math


@pytest.mark.parametrize(
    'prose',
    [
        r'A \$100 bill buys a \$50 bill.',
        'A $100 bill buys a $50 bill.',
    ],
)
def test_prices_are_not_equations(prose):
    result = render(prose)

    assert '<math' not in result.html
    assert '$100 bill buys a $50 bill.' in result.html
    assert not result.has_math


def test_invalid_tex_shows_its_source_instead_of_failing_the_save():
    html = html_of('$$ \\frac{ $$')

    assert f'<code class="{MATH_ERROR_CLASS}">\\frac{{</code>' in html


def test_word_count_leaves_out_code_math_and_heading_links():
    markdown = (
        '## Two words\n\n'
        'Three more words `not_this_code` $x + y$.\n\n'
        '```python\nnot counted at all\n```\n\n'
        '$$ a + b + c $$\n\n'
        '![not the alt either](/img/a.png "nor the caption")\n'
    )

    assert render(markdown).word_count == 5


def test_text_for_search_is_the_prose_alone_one_line_per_block():
    markdown = (
        '## Two words\n\n'
        'Three **more**\nwords `not_this_code` $x + y$.\n\n'
        '```python\nnot indexed at all\n```\n\n'
        '$$ a + b + c $$\n\n'
        '- a [linked](https://example.com) item\n\n'
        '![not the alt either](/img/a.png "nor the caption")\n'
    )

    assert render(markdown).text == 'Two words\nThree more words .\na linked item'


def test_text_holds_the_same_words_as_the_count():
    result = render('One, two and three.\n\n::: note\nFour five.\n:::\n')

    assert len(result.text.split()) == result.word_count == 6


@pytest.mark.parametrize(
    ('markdown', 'forbidden'),
    [
        ('<script>alert(1)</script>', ('<script', 'alert')),
        ('<img src="/a.png" onerror="alert(1)">', ('onerror', 'alert')),
        ('<p onclick="alert(1)">x</p>', ('onclick', 'alert')),
        ('<a href="javascript:alert(1)">x</a>', ('javascript:',)),
        ('<a href="JaVaScRiPt:alert(1)">x</a>', ('alert',)),
        ('<a href="data:text/html,hi">x</a>', ('data:',)),
        ('<img src="data:image/svg+xml,x">', ('data:',)),
        ('[x](javascript:alert(1))', ('href',)),
        ('![x](javascript:alert(1))', ('src=',)),
        ('<iframe src="https://evil.test"></iframe>', ('iframe',)),
        ('<style>p { display: none }</style>', ('<style', 'display')),
        ('<form action="/x"><input></form>', ('<form', '<input')),
        ('<p style="position: fixed">x</p>', ('style', 'fixed')),
        ('<svg onload="alert(1)"></svg>', ('svg', 'onload')),
        ('<math><mi href="javascript:alert(1)">y</mi></math>', ('href', 'javascript:')),
        (
            '<math><annotation-xml encoding="text/html"><img src=x onerror=alert(1)>'
            '</annotation-xml></math>',
            ('onerror', 'annotation-xml'),
        ),
        ('$$ \\href{javascript:alert(1)}{x} $$', ('href', 'javascript:')),
        ('![a](/a.png){onerror="alert(1)"}', ('onerror',)),
    ],
)
def test_nothing_in_the_markdown_can_run_a_script(markdown, forbidden):
    html = html_of(markdown)

    for text in forbidden:
        assert text not in html


EXERCISES = """Texto.

## Exercícios

1. Primeira, com $1:2$.
2. Segunda.
3. Terceira.

**Respostas.** 1: $\\frac{1}{2}$. 2: dois, com `x 3: y`. 3: três.

## Depois

Fim.
"""


def test_exercises_go_in_their_own_section_until_the_next_h2():
    html = html_of(EXERCISES)

    section = html.split('<section class="exercises" aria-labelledby="exercícios">\n')
    assert len(section) == 2
    inside, after = section[1].split('</section>\n')
    assert inside.startswith('<h2 id="exercícios">Exercícios')
    assert '<li>Terceira.</li>' in inside
    assert after.startswith('<h2 id="depois">')
    assert render(EXERCISES).toc[0]['text'] == 'Exercícios'


@pytest.mark.parametrize('heading', ['Exercícios', 'Exercicios', 'EXERCÍCIOS'])
def test_the_heading_is_matched_without_case_or_accents(heading):
    assert '<section class="exercises"' in html_of(f'## {heading}\n\n1. Um.\n')


def test_the_section_ends_before_the_footnotes():
    html = html_of('A[^1]\n\n## Exercícios\n\n1. Um.\n\n[^1]: nota\n')

    assert html.index('</section>\n<hr class="footnotes-sep">') > 0


def test_the_answers_paragraph_is_folded_into_a_list():
    html = html_of(EXERCISES)

    answers = html.split('<details class="answers"><summary>Ver respostas</summary>')[1]
    answers = answers.split('</details>')[0]
    assert answers.count('<li>') == 3
    assert '<li>dois, com <code>x 3: y</code>.</li>' in answers
    assert '<li>três.</li>' in answers
    assert 'Respostas.' not in answers
    # Math inside an answer is still MathML.
    assert '<mfrac>' in answers


@pytest.mark.parametrize('answers', ['1: a. 3: c.', '1: a. 2: b. 4: d.', '1: só uma.'])
def test_answers_without_clean_numbering_stay_one_paragraph(answers):
    html = html_of(f'## Exercícios\n\n1. Um.\n\n**Respostas.** {answers}\n')

    assert (
        '<details class="answers"><summary>Ver respostas</summary>\n'
        f'<p><strong>Respostas.</strong> {answers}</p>\n</details>'
    ) in html


def test_an_answers_paragraph_outside_the_exercises_is_left_alone():
    html = html_of('**Respostas.** 1: a 2: b\n')

    assert '<details' not in html


def test_a_resposta_container_sits_under_its_exercise():
    html = html_of(
        '## Exercícios\n\n1. Quanto é $2^3$?\n\n   ::: resposta\n   É $8$.\n   :::\n'
    )

    item = html.split('<li>')[1].split('</li>')[0]
    assert '<details class="answer"><summary>Ver resposta</summary>' in item
    assert '<mn>8</mn>' in item.split('Ver resposta')[1]


def test_an_article_without_exercises_renders_as_before():
    from website import markdown

    source = '# T\n\n## Parte\n\nTexto com $x$ e [link](https://a.com).\n\n1. Um.\n'
    markdown._parser.core.ruler.disable('exercises')
    try:
        before = html_of(source)
    finally:
        markdown._parser.core.ruler.enable('exercises')

    assert html_of(source) == before


def test_sanitiser_keeps_the_exercise_markup_but_not_scripts():
    html = clean_html(
        '<section class="exercises" aria-labelledby="x" onclick="evil()">'
        '<details class="answer" open><summary>Ver</summary>'
        '<script>alert(1)</script><p>ok</p></details></section>'
    )

    assert '<section class="exercises" aria-labelledby="x">' in html
    assert '<details class="answer"><summary>Ver</summary><p>ok</p></details>' in html
    assert 'script' not in html
    assert 'evil' not in html
