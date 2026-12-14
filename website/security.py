"""
Security headers sent with every response the function makes.

The Content Security Policy is defence in depth on top of the nh3 sanitiser in
website/markdown.py: even if stored HTML slipped a script through, the browser
would refuse to run it. The one inline script, the theme snippet in base.html,
is allowed by its hash, computed from the template when the app starts.
"""

import base64
import hashlib

from jinja2 import Environment

THEME_SCRIPT_TEMPLATE = 'partials/theme_script.js'

# Article images and project covers live in Vercel Blob; Vercel's image
# optimiser serves resized copies from the site itself.
BLOB_IMAGES = 'https://*.public.blob.vercel-storage.com'

# An article's video: its thumbnail, and the player loaded when it is clicked.
YOUTUBE_THUMBNAILS = 'https://i.ytimg.com'
YOUTUBE_PLAYER = 'https://www.youtube-nocookie.com'

# While true the policy is only reported in the browser console, never
# enforced. Used to try a new policy on a preview deployment first.
REPORT_ONLY = False


def script_hash(source: str) -> str:
    digest = hashlib.sha256(source.encode()).digest()
    return f"'sha256-{base64.b64encode(digest).decode()}'"


def content_security_policy(theme_script: str) -> str:
    directives = {
        'default-src': "'self'",
        'script-src': f"'self' {script_hash(theme_script)}",
        # Templates still use style="" attributes.
        'style-src': "'self' 'unsafe-inline'",
        'img-src': f"'self' data: {BLOB_IMAGES} {YOUTUBE_THUMBNAILS}",
        'font-src': "'self'",
        'frame-src': YOUTUBE_PLAYER,
        'connect-src': "'self'",
        'frame-ancestors': "'none'",
        'base-uri': "'self'",
        'form-action': "'self'",
        'object-src': "'none'",
    }
    return '; '.join(f'{name} {value}' for name, value in directives.items())


def headers(jinja_env: Environment) -> dict[str, str]:
    """The headers for every response, rendered once at startup."""
    theme_script = jinja_env.get_template(THEME_SCRIPT_TEMPLATE).render()
    csp_header = (
        'Content-Security-Policy-Report-Only'
        if REPORT_ONLY
        else 'Content-Security-Policy'
    )
    return {
        'X-Content-Type-Options': 'nosniff',
        'Referrer-Policy': 'strict-origin-when-cross-origin',
        'Permissions-Policy': 'camera=(), microphone=(), geolocation=(), interest-cohort=()',
        csp_header: content_security_policy(theme_script),
    }
