# Portfolio

Flask/Jinja site on Vercel with Supabase Postgres. `README.md` covers the setup.

## Commands

Run from Git Bash. `run.sh` finds `.venv` by itself.

- `./run.sh test`: pytest. Never touches a database.
- `./run.sh lint`: ruff check and format check.
- `./run.sh assets`: refresh the asset hashes after editing `public/css`, `js` or `fonts`.
- `gh` isn't on PATH: use `"/c/Program Files/GitHub CLI/gh.exe"`.

## Production safety

The local `.env` points at the **production** database, and every push to `main`
deploys to production.

- Never run a migration, data script or any other write against the database
  without an explicit yes from the owner in this conversation. Reads are fine.
- Back up before any data change, and offer a dry run first.
- Never print, commit or ask for secrets in chat. The owner adds them to `.env`
  and the Vercel dashboard.
- Tests must stay offline. `tests/conftest.py` fails any test that opens a real
  connection; keep that guard.

## Implementing an issue

Features are built one at a time from GitHub issues, taken by milestone (Wave 1,
then Wave 2, then Wave 3), lowest number first within a milestone, skipping any
whose "Depends on" is still open. Each issue holds the plan and acceptance
criteria. Sessions are cleared between features, so read the issue first and
check `git log` and merged PRs for what earlier features changed.

1. Branch from an up-to-date `main`: `feature/<issue>-<short-name>`.
2. Implement in small commits, adding tests for new behaviour.
3. `./run.sh test` and `./run.sh lint` must pass.
4. Push and open a PR that closes the issue. List under **Manual steps** anything
   the owner must do: secrets, dashboard setup, migrations, data scripts.
5. Merge it yourself once tests, lint and CI (the GitHub Actions `checks` job)
   pass, with no need to ask. Merging deploys to production, so don't merge
   while the PR has **Manual steps** the owner hasn't done yet (a migration, a
   secret): say what is waiting instead.
   The production database rule above still holds.
   A ruleset on `main` requires a green `checks` job on a branch that is up to
   date with `main`: if `main` has moved, run `gh pr update-branch`, wait for CI
   again, then merge. Never try to bypass it.

The `claude` label marks issues that scheduled sessions pick up and merge without
the owner. It only goes on an issue with no manual step, no open dependency and
no decision pending. A session that stops to wait for the owner labels the issue
`precisa-do-joao`.

The owner often works from a phone: batch questions, keep them answerable in one
line, and list anything that needs the desktop up front.

## Commits and PRs

- Commits are authored by the owner alone: no `Co-Authored-By` trailer, and no
  other line crediting Claude, in commit messages or PR descriptions.

## Conventions

- Migrations are numbered and additive: `003` images, `004` Markdown, `005`
  search, `006` admin, `007` visibility, `008` drop legacy content. A new one
  takes the next free number; `009` Portuguese search, `010` series and `011`
  article video are reserved. Removing anything goes in a later migration, after
  a backup.
- A migration must run on production before the PR that depends on it merges.
- All SQL lives in `website/db.py` and uses bound parameters.
- Dependencies are pinned. Runtime ones go in `requirements.txt` and dev ones in
  `requirements-dev.txt`. Don't add a `pyproject.toml`: Vercel would read it as a
  dependency manifest.
- Static files live in `public/`, served from the site root.
- Templates link CSS, JS and fonts through `asset_url('/css/x.css')`, which adds
  `?v=<hash>`; `vercel.json` caches those URLs for a year. The hashes live in
  `website/asset_versions.json` (Vercel leaves `public/` out of the function):
  after changing anything in `public/css`, `js` or `fonts`, run `./run.sh assets`.
  The tests fail while it is stale.
