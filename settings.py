import os
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()

# Vercel sets VERCEL=1 in every build and function environment.
ON_VERCEL = os.environ.get('VERCEL') == '1'

# Supabase hands you a single connection string. When it is set it wins over the
# individual POSTGRES_* vars below, which stay around for a local postgres.
DATABASE_URL = os.environ.get('DATABASE_URL')

DEFAULT_POSTGRES_HOST = os.environ.get('POSTGRES_HOST', 'localhost')
DEFAULT_POSTGRES_PORT = int(os.environ.get('POSTGRES_PORT', 5432))
DEFAULT_POSTGRES_USER = os.environ.get('POSTGRES_USER', 'postgres')
DEFAULT_POSTGRES_PASSWORD = os.environ.get('POSTGRES_PASSWORD', 'password')
DEFAULT_POSTGRES_DB = os.environ.get('POSTGRES_DB', 'postgres')

# Supabase requires TLS; a local postgres normally does not have it configured.
POSTGRES_SSLMODE = os.environ.get('POSTGRES_SSLMODE', 'prefer')

# Every function instance builds its own pool, so the real ceiling against
# Supabase is POOL_MAX_SIZE * live instances. A min of 0 means an idle instance
# holds no connection open.
POOL_MIN_SIZE = int(os.environ.get('POOL_MIN_SIZE', 0))
POOL_MAX_SIZE = int(os.environ.get('POOL_MAX_SIZE', 2))

# Supabase's transaction pooler (port 6543) cannot hold session-level prepared
# statements, so psycopg's automatic preparing has to be turned off there.
PREPARE_THRESHOLD = None if os.environ.get('USE_TRANSACTION_POOLER') else 5

CONTENT_KINDS = ('article', 'project')

# Site-wide metadata, the same values the Next.js root layout declared.
# Absolute links (canonical/OpenGraph URLs, RSS, sitemap, share links) point
# here. An explicit SITE_URL wins; on Vercel it otherwise follows the project's
# production domain, which is the .vercel.app one until a custom domain is
# attached and then switches over by itself.
# Elsewhere (local runs, tests) it falls back to DEFAULT_SITE_URL, which is the
# production domain until a custom domain is bought (#52).
DEFAULT_SITE_URL = 'https://portfolio-fawn-nine-u0ag9g09fr.vercel.app'
_PRODUCTION_HOST = os.environ.get('VERCEL_PROJECT_PRODUCTION_URL')
SITE_URL = os.environ.get('SITE_URL') or (
    f'https://{_PRODUCTION_HOST}' if _PRODUCTION_HOST else DEFAULT_SITE_URL
)
SITE_TITLE = 'João Vitor Witt'
SITE_DESCRIPTION = 'Entusiasta de programação, matemática e física.'
SITE_CREATOR = 'João Vitor'
SITE_KEYWORDS = (
    'Programação',
    'Ciência da Computação',
    'Matemática',
    'Física',
    'Desenvolvimento de Software',
    'Algoritmos',
    'Desenvolvimento Web',
    'JavaScript',
    'Python',
    'Pesquisa em Física',
    'Conceitos Matemáticos',
    'Conteúdo Educacional',
)

# Profiles linked from the footer and the about page, in this order. `name` is
# the link's aria-label and `icon` a name from partials/icons.html. The only
# place these URLs are written: templates render them from here.
SOCIAL_LINKS = (
    {'name': 'GitHub', 'url': 'https://github.com/joaovitorwitt', 'icon': 'github'},
    {
        'name': 'YouTube',
        'url': 'https://www.youtube.com/channel/UCPeHjk3fEPzK0RKHpQG7gJw',
        'icon': 'youtube',
    },
    {
        'name': 'LinkedIn',
        'url': 'https://www.linkedin.com/in/joaovitorwitt/',
        'icon': 'linkedin',
    },
    {
        'name': 'X (Twitter)',
        'url': 'https://twitter.com/joaovitorwitt',
        'icon': 'x-twitter',
    },
    {
        'name': 'Instagram',
        'url': 'https://www.instagram.com/joaaovitorwitt/',
        'icon': 'instagram',
    },
)

# The series of the articles repository (its series/ folder), from the slug an
# article's `serie:` front matter field gives to the name shown on the site.
# Saving an article with a slug missing here warns but still stores it.
SERIES = {
    'matematica-basica': 'Matemática básica',
    'fisica-basica': 'Física básica',
    'computacao': 'Computação',
}

# Publish times are typed in the admin and shown on the site in this zone, and
# stored in UTC. Brazil has had no daylight saving since 2019, but the zone keeps
# that right if it comes back.
SITE_TIMEZONE = ZoneInfo('America/Sao_Paulo')

# The content of Google Search Console's verification tag (the HTML tag
# method). When set, every public page carries
# <meta name="google-site-verification">; empty leaves the tag out.
GOOGLE_SITE_VERIFICATION = os.environ.get('GOOGLE_SITE_VERIFICATION', '').strip()

# Fallback preview image for link unfurls on pages without their own.
SITE_IMAGE = '/img/about.jpg'
SITE_IMAGE_WIDTH = 958
SITE_IMAGE_HEIGHT = 958

# How long a page stays fresh. Articles are published rarely, so minutes are
# safe; a new post simply takes up to this long to appear.
CACHE_MAX_AGE = int(os.environ.get('CACHE_MAX_AGE', 300))

# Window after expiry where a cache may serve the stale copy while it refetches.
CACHE_STALE_WHILE_REVALIDATE = int(
    os.environ.get('CACHE_STALE_WHILE_REVALIDATE', 86400)
)

# Lets the admin clear Vercel's CDN cache after each save (website/cache.py).
# A token scoped to this project, from vercel.com/account/tokens, and the
# project ID from Settings -> General. VERCEL_TEAM_ID is only needed with a
# token that isn't scoped to a team or project. Without them, saving still works
# and changes show up within CACHE_MAX_AGE.
VERCEL_API_TOKEN = os.environ.get('VERCEL_API_TOKEN')
VERCEL_PROJECT_ID = os.environ.get('VERCEL_PROJECT_ID')
VERCEL_TEAM_ID = os.environ.get('VERCEL_TEAM_ID')

# Signs the session cookie of the admin area. Required on Vercel: without it
# create_app() refuses to start. 32+ random bytes, never committed.
SECRET_KEY = os.environ.get('SECRET_KEY')

# How long an admin stays signed in.
ADMIN_SESSION_HOURS = 8

# Wrong passwords in a row before the account locks, and for how long.
ADMIN_MAX_ATTEMPTS = 5
ADMIN_LOCK_MINUTES = 15

# SHA-256 of the token that lets the articles repository publish through
# POST /api/articles. scripts/create_publish_token.py makes both. Without it the
# endpoint refuses every request.
PUBLISH_TOKEN_HASH = os.environ.get('PUBLISH_TOKEN_HASH', '').strip().lower()

# Vercel refuses request bodies above 4.5 MB before they reach the function.
# The same cap locally means an upload that works here works there too.
MAX_UPLOAD_BYTES = 4_500_000
