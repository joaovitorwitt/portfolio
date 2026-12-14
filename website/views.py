import logging

from flask import (
    Blueprint,
    Response,
    abort,
    g,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)

import settings
from website import feeds, preview, publish, search, seo
from website.db import ContentRepository

log = logging.getLogger(__name__)

bp = Blueprint('pages', __name__)

repository = ContentRepository()

# The old API's default page size; comfortably above what exists today.
LIST_LIMIT = 50

# The English articles deleted in #21, which search engines and other sites
# still link to. Each maps to the slug of its pt-BR replacement, answered with a
# 301, or to None while it has none, answered with a 410 Gone. Once a
# replacement is published, change its None to the new slug.
RETIRED_ARTICLES: dict[str, str | None] = {
    'stop-studying-programming': None,
    'write-better-commit-messages': None,
    'walking-on-thin-ice-with-ai': None,
    'the-importance-of-documenting-your-projects': None,
    'write-code-like-a-human': None,
    'how-ai-will-transform-education': None,
    'everything-you-need-to-know-about-web3': None,
    'the-real-reason-to-learn-design-patterns': None,
    'the-myth-of-the-10x-developer': None,
    'the-computer-science-landscape': None,
    'perhaps-humanity-will-never-reach-the-stars': None,
    'how-the-laws-of-newton-shape-our-reality': None,
    'how-the-measurement-of-units-changed-physics': None,
    'kinematics-in-one-dimension': (
        'qual-cai-primeiro-o-martelo-ou-a-pena-cinematica-em-uma-dimensao'
    ),
}


def get_or_404(kind: str, slug: str) -> dict:
    item = repository.get_by_slug(kind, slug)
    if item is None:
        abort(404)

    return item


def series_order(part: dict) -> tuple:
    """The order repository.series() gives: by `ordem`, empty last, then date."""
    order = part.get('series_order')
    return (order is None, order or 0, part['created_at'])


def series_box(item: dict, previewing: bool = False) -> dict | None:
    """
    The article's place among the visible articles of its series. The position
    is counted, not read from `ordem`, so a part not yet published leaves no gap.
    A preview counts the scheduled article in, as it will be once it is out.
    """
    if not item.get('series'):
        return None

    parts = repository.series(item['series'])
    if previewing:
        parts = sorted([*parts, item], key=series_order)
    slugs = [part['slug'] for part in parts]
    if item['slug'] not in slugs:
        return None

    return {
        'name': settings.SERIES.get(item['series'], item['series']),
        'position': slugs.index(item['slug']) + 1,
        'parts': parts,
    }


def video_embed(item: dict) -> dict | None:
    """
    The links for the article's video. The id is checked again here, so nothing
    but a well-formed one ever reaches a URL or an attribute.
    """
    video_id = publish.youtube_id(item.get('video_url') or '')
    if video_id is None:
        return None

    return {
        'url': publish.YOUTUBE_WATCH + video_id,
        'thumbnail': publish.YOUTUBE_THUMBNAIL.format(video_id),
        'embed': publish.YOUTUBE_EMBED.format(video_id),
    }


@bp.route('/')
def index():
    return render_template(
        'index.html',
        jsonld=seo.home(),
        articles=repository.search(kind='article', limit=3),
        projects=repository.search(kind='project', limit=3),
    )


@bp.route('/about')
def about():
    return render_template('about.html', meta={'title': 'Sobre'}, jsonld=seo.about())


@bp.route('/articles')
def articles():
    """
    The full list, or search results when `q` is set, optionally within one tag.
    With `partial=1` only the results come back, for search.js to swap in.
    """
    query = search.clean_query(request.args.get('q'))
    tag = request.args.get('tag', '').strip() or None

    if query:
        found = [
            row | {'snippet': search.highlight(row['snippet'])}
            for row in repository.search_text(
                'article', query, tag=tag, limit=LIST_LIMIT
            )
        ]
    else:
        found = repository.search(kind='article', tag=tag, limit=LIST_LIMIT)

    context = {
        'articles': found,
        'query': query,
        'tag': tag,
        'tags': repository.tags('article'),
    }
    # Filtered pages are endless variations on /articles: the canonical link
    # already points there, and noindex keeps them out of search engines.
    filtered = bool(query or tag)

    if request.args.get('partial') == '1':
        response = make_response(render_template('articles/results.html', **context))
        response.headers['X-Robots-Tag'] = 'noindex'
        return response

    return render_template(
        'articles/list.html',
        **context,
        meta={
            'title': 'Artigos',
            'description': 'Artigos sobre matemática, física e ciência da computação, por João Vitor Witt.',
            'noindex': filtered,
        },
    )


@bp.route('/articles/<slug>')
def article(slug: str):
    item = repository.get_by_slug('article', slug)
    previewing = False
    if item is None and preview.opens(request.args.get('preview'), slug):
        item = repository.get_scheduled('article', slug)
        previewing = item is not None
    if item is None:
        # The database goes first, so an article published under an old slug
        # is shown rather than redirected.
        if slug not in RETIRED_ARTICLES:
            abort(404)
        replacement = RETIRED_ARTICLES[slug]
        if replacement is None:
            abort(410)
        return redirect(url_for('pages.article', slug=replacement), 301)

    # Fetch one extra so there's still something left after the current
    # article (which necessarily has this tag too) is filtered out.
    related = []
    if item['tags']:
        candidates = repository.search(kind='article', tag=item['tags'][0], limit=4)
        related = [a for a in candidates if a['slug'] != item['slug']][:3]

    modified_time = (
        item['updated_at'] if item['updated_at'] != item['created_at'] else None
    )
    url = url_for('pages.article', slug=item['slug'])

    if previewing:
        # Never stored by the CDN or the browser, never indexed.
        g.no_store = True

    response = make_response(
        render_template(
            'articles/detail.html',
            jsonld=seo.blog_posting(item, seo.absolute(url), modified_time),
            article=item,
            preview_release=preview.release_time(item['created_at'])
            if previewing
            else None,
            related=related,
            series=series_box(item, previewing),
            video=video_embed(item),
            adjacent=repository.adjacent('article', item['created_at']),
            meta={
                'title': item['title'],
                'description': item['description'],
                'type': 'article',
                'image': item['image_url'],
                'image_width': item['image_width'],
                'image_height': item['image_height'],
                'published_time': item['created_at'],
                'modified_time': modified_time,
                'tags': item['tags'],
                'noindex': previewing,
            },
        )
    )
    if previewing:
        response.headers['X-Robots-Tag'] = 'noindex'
    return response


@bp.route('/projects')
def projects():
    return render_template(
        'projects/list.html',
        projects=repository.search(kind='project', limit=LIST_LIMIT),
        meta={'title': 'Projetos'},
    )


@bp.route('/projects/<slug>')
def project(slug: str):
    item = get_or_404('project', slug)

    return render_template(
        'projects/detail.html',
        project=item,
        meta={
            'title': item['title'],
            'description': item['description'],
            'image': item['image_url'],
            'image_width': item['image_width'],
            'image_height': item['image_height'],
        },
    )


@bp.route('/rss.xml')
def rss():
    articles = repository.search(kind='article', limit=feeds.RSS_LIMIT)
    return Response(feeds.build_rss(articles), mimetype='application/rss+xml')


@bp.route('/sitemap.xml')
def sitemap():
    return Response(
        feeds.build_sitemap(
            repository.search(kind='article', limit=100),
            repository.search(kind='project', limit=100),
        ),
        mimetype='application/xml',
    )


@bp.route('/robots.txt')
def robots():
    return Response(feeds.build_robots(), mimetype='text/plain')


@bp.app_errorhandler(404)
def not_found(_error):
    return render_template('404.html', meta={'title': 'Página não encontrada'}), 404


@bp.app_errorhandler(410)
def gone(_error):
    return render_template(
        '404.html',
        code=410,
        message='Esta página foi removida.',
        meta={'title': 'Página removida'},
    ), 410


@bp.route('/health')
def health():
    return jsonify({'status': 'ok'})
