"""
Makes a new token for POST /api/articles and prints it with its hash. Nothing is
stored: copy each value to where it says. Run it in your own terminal, since the
token is a secret.

    python scripts/create_publish_token.py
"""

import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from website.auth import hash_token  # noqa: E402


def main() -> int:
    token = secrets.token_urlsafe(32)
    print('Articles repository, Actions secret PORTFOLIO_PUBLISH_TOKEN:')
    print(f'  {token}')
    print('Vercel, environment variable PUBLISH_TOKEN_HASH (Production):')
    print(f'  {hash_token(token)}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
