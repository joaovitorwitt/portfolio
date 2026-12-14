# portfolio

Source for [the site](https://portfolio-fawn-nine-u0ag9g09fr.vercel.app): a Flask app that
server-renders every page with Jinja, reads articles and projects from Supabase
Postgres, and deploys to Vercel. It replaces the old Next.js front end
(`websitefront`) and Flask JSON API (`website-backend`).

## Layout

```
app.py              Vercel entrypoint: exposes `app`
settings.py         configuration, read from the environment / .env
website/
  __init__.py       create_app()
  views.py          page routes, rss.xml, sitemap.xml
  admin.py          the admin area under /admin
  api.py            POST /api/articles, for the articles repository
  saving.py         checks and saves an article, for the admin and the API
  auth.py           admin login: password hashes, lockout, session, CSRF;
                    the API's token
  publish.py        turns an uploaded artigo.md and its images into a row
  db.py             connection pool, ContentRepository and the admin's writes
  markdown.py       renders Markdown to safe HTML, when saving
  templates/        Jinja templates
public/             static files (css, js, img, resume), served at the site root
migrations/         SQL schema, applied by hand in order
scripts/            maintenance scripts
```

Static files live in `public/` rather than Flask's `static/`, because Vercel
serves `public/` straight from its CDN. In local development Flask mounts the
same folder at `/`, so asset URLs are the same in both places.

## Local development

Needs Python 3.12+ (Vercel runs 3.12, pinned in `.python-version`).

```bash
python -m venv .venv
./run.sh install          # runtime + dev requirements into .venv
cp .env.example .env      # then fill in DATABASE_URL
./run.sh server           # http://localhost:8000
./run.sh test             # pytest, never touches a database
./run.sh lint             # ruff check + format check
```

`run.sh` uses `.venv` automatically, so the venv doesn't need to be activated.
On Windows, run it from Git Bash.

CI (GitHub Actions) runs `./run.sh lint` and `./run.sh test` on every PR and push to `main`.

## Database

There is one `content` table holding both articles (`kind = 'article'`) and
projects (`kind = 'project'`). See `migrations/`. All queries go through
`ContentRepository` in `website/db.py` and use bound parameters.

On Vercel, `DATABASE_URL` must be Supabase's **transaction pooler** URI
(port 6543) with `USE_TRANSACTION_POOLER=1`, which turns off psycopg's prepared
statements. Each function instance keeps a small pool (`POOL_MAX_SIZE`,
default 2).

## Articles

An article's source is the Markdown in `body_md`. Saving renders it once, through
`website/markdown.py`, into `body_html`, `has_math`, `toc`, `word_count` and
`body_text`, and pages only read those, so rendering costs nothing per request.

The renderer is in `requirements.txt`, because the admin renders on save.

Besides CommonMark:

| Write | Get |
| --- | --- |
| `![alt](url "caption"){width=1920 height=1080}` | a figure with a caption; the size stops the page jumping as it loads |
| `$x_1$`, `$$ \frac{a}{b} $$` | MathML, which needs no script. A price like `$100` stays text |
| `::: quote` ... `— Author` ... `:::` | a pull quote, with a last line starting with `—` as its attribution |
| `::: note`, `::: warning` | a callout |
| `## Exercícios` | everything up to the next `## ` in a panel set apart from the text |
| `::: resposta` ... `:::` inside an exercise's list item | its answer, folded under a "Ver resposta" button |
| `**Respostas.** 1: … 2: … 3: …`, under `## Exercícios` | the older form: one folded "Ver respostas", with a list when the numbers run 1, 2, 3… (numbers in math or code don't count), the paragraph as it is otherwise |
| ` ```python ` | code highlighted by Pygments, coloured by `code.modules.css` |
| tables, `~~gone~~`, `[^1]` footnotes | the usual |

Links starting with `http` open in a new tab with `rel="noopener"`. Everything is
sanitised with `nh3` against a fixed allow-list, raw HTML included, so nothing in
the Markdown can run a script. `## ` and `### ` headings get an id and a `#` link,
and a page with at least three of them shows a table of contents.

To render everything again after changing the renderer:

```bash
python scripts/render_all.py --dry-run  # lists the rows that would change
python scripts/render_all.py --apply    # copies the table, then stores them
```

`--apply` first copies `content` to `content_backup_<yyyymmdd>`. It doesn't touch
`updated_at`: rendering again isn't an edit.

## Admin

`/admin` is where articles are published, edited and deleted, without SQL.
Articles are written and reviewed in
[joaovitorwitt/articles](https://github.com/joaovitorwitt/articles); once one is
ready, upload its `artigo.md` together with the files from its `imagens/` folder.

- **Fields:** title, description, tags and date fill in from the front matter
  (`titulo`, `descricao`, `tags`, `data`). Anything typed in the form wins. The
  slug comes from the title. Tags are saved in lowercase.
- **Series:** `serie` (a slug, such as `matematica-basica`) and `ordem` (1, 2,
  …) come only from the front matter: the form has no field for them. An
  article that has them shows "Parte 2 de 3 da série …" under its date, which
  opens to the series' published articles in order. Both left empty means no
  series, and saving a file without them clears an old one. An `ordem` that
  isn't a whole number from 1 up, or one of the two without the other, stops
  the save. The displayed names live in `settings.SERIES`; a slug missing there
  is saved with a warning and shown as it is. Needs migration `010`.
  Previous/next at the bottom of an article still follows publication date.
- **Video:** `video` takes the link to the article's YouTube video
  (`youtube.com/watch?v=…`, `youtu.be/…` or `youtube.com/shorts/…`) and is
  stored as `https://www.youtube.com/watch?v=<id>`. It also comes only from the
  front matter. The article then shows the video's thumbnail under its cover;
  YouTube's player (from youtube-nocookie.com) loads only when it is clicked,
  and without JavaScript the thumbnail is a link to the video. A link to
  another site, a playlist or a channel stops the save; no `video` clears an
  old one. Needs migration `011`.
- **Images:** each relative reference, such as `![x](imagens/x.png)`, is matched
  to a chosen file by name, uploaded to Blob and pointed at it with its size. A
  path with spaces must be written as `<imagens/a b.png>` or with `%20`. Images
  already uploaded are found again on a later edit, so re-uploading a corrected
  `artigo.md` doesn't need them a second time.
- **Saving** stores the whole render, as `render_all.py` does, and never writes
  the generated `search` column. It then clears Vercel's CDN cache, so the
  change is live on the next visit. If that fails, the save stands and the page
  catches up within the 5-minute cache. A "Clear the site cache" button does the
  same by hand, for changes made outside the admin.
- **Warnings, not errors:** images still missing, a `status` other than
  `pronto`, a description over 160 characters, an equation that didn't convert.
- **Limit:** Vercel refuses requests over 4.5 MB. Save with fewer images and add
  the rest through Edit.
- **Hiding:** "Hide from the site" takes an article off every public page
  (lists, search, tags, previous/next, RSS, sitemap) and its address answers
  404, while the row stays in the database. "Show on the site" brings it back.
  Hiding isn't an edit, so `updated_at` doesn't change, and the slug stays
  taken. It needs the `hidden` column from migration `007`.
- **Scheduling:** the publish date is the article's `created_at`, and an
  article dated in the future stays off every public page, as a hidden one does,
  until that moment. It then appears by itself: public queries check
  `created_at <= now()` on every request, so nothing runs at the publish time.
  Dates and times are typed and shown in Brasília time (`SITE_TIMEZONE`) and
  stored in UTC.
  - The form takes a date and time; front matter takes `data: 2026-12-20` or
    `data: "2026-12-20 18:00"`.
  - A date without a time goes out at 09:00 Brasília (12:00 UTC) when it's still
    ahead. When it's today or earlier, the time is never later than now, so
    today's date before 09:00 publishes at once. No date at all means now.
  - To publish early, set the date to now or earlier and save.
  - An edit before the publish time doesn't make the article read as updated:
    `updated_at` never goes below `created_at`.
  - The first visitor after the publish time may still get the cached home
    page, list or RSS while Vercel refreshes it (`stale-while-revalidate`). The
    article's own address works at once, because a 404 is never cached.
  - **Preview link:** `/articles/<slug>?preview=<token>` shows a scheduled
    article as it will look, with a "Prévia: sai em …" banner, to anyone with
    the link and no login. The token is the slug signed with `SECRET_KEY`
    (`website/preview.py`), lasts 7 days and opens that one article only;
    hidden ones never. A bad or expired token is a plain 404, and once the
    article is out the link shows the normal page. Previews are `no-store`
    and `noindex`. The admin list links it as **Preview**, and the publishing
    API returns it as `preview_url`. Rotating `SECRET_KEY` voids every link.

Signing in uses the `admin_users` table (migration `006`): a username and a
scrypt password hash. Five wrong passwords lock the account for 15 minutes,
counted in the table so every function instance agrees. The session is Flask's
signed cookie (`SECRET_KEY`), lasts 8 hours, and every form carries a CSRF
token. Every response under `/admin` is `private, no-store` and `noindex`, and
never gets the CDN header.

To create the account, or set a new password and unlock it:

```bash
python scripts/create_admin.py   # asks for the username and password
```

## Publishing API

`POST /api/articles` publishes an article without the admin form. A GitHub
Action in [joaovitorwitt/articles](https://github.com/joaovitorwitt/articles)
calls it when an article is merged. It shares the admin's save
(`website/saving.py`), so the fields, images, dates and warnings work as
described above.

The request is `multipart/form-data`, with the header
`Authorization: Bearer <token>`:

| Field | Value |
| --- | --- |
| `slug` | required. An article that has it is updated, otherwise one is created |
| `markdown` | required, the `artigo.md` file |
| `images[]` | one per image the Markdown references |
| `cover` | the cover, not an SVG. Without it an update keeps the current one |

| Status | Body |
| --- | --- |
| `201` created, `200` updated | `{"id", "slug", "url", "created", "warnings": []}`, plus `"preview_url"` when the article is scheduled and not hidden |
| `400` something in the article is wrong; nothing saved | `{"errors": []}` |
| `401` missing or wrong token, or `PUBLISH_TOKEN_HASH` isn't set | `{"errors": []}` |
| `413` over 4.5 MB | `{"errors": []}`, or Vercel's own text when it refuses first |
| `502` Vercel Blob failed; nothing saved, so try again | `{"errors": []}` |

An update replaces the title, description, tags and text with the file's, so
edits typed in the admin are lost unless they're in the articles repository too.
It leaves a hidden article hidden, with a warning. Images that haven't changed
aren't uploaded again.

To create the token, or replace it:

```bash
python scripts/create_publish_token.py   # prints the token and its hash
```

The hash goes in Vercel as `PUBLISH_TOKEN_HASH` (Production), followed by a
redeploy, and the token in the articles repository as the Actions secret
`PORTFOLIO_PUBLISH_TOKEN`. The old token stops working with that redeploy.

## Search

`/articles?q=…` searches with Postgres full-text search, and `&tag=…` narrows the
list to one tag, with or without a query. Migration `005` adds:

- `body_text`, the plain prose that the renderer produces, without code or math.
- `search`, a generated `tsvector` that weights the title highest, then the
  description and tags, then `body_text`. It has a GIN index.
- `pg_trgm` and a trigram index on `title`. When nothing matches, titles close
  to the query are shown instead, so "cinematca" still finds cinemática.

Migration `009` switches the index and the queries to `portuguese_unaccent`, a
text search configuration that strips accents with `unaccent` and then stems in
Portuguese: "fisica" finds "física" and "primo" finds "primos". The typo fallback
compares unaccented, lowercased titles. The configuration's name is
`SEARCH_CONFIG` in `website/db.py`.

The query reads quoted phrases, `-word` and `or`, and the last word also matches
as a prefix, so "cinem" finds "cinemática". The SQL is in `website/db.py` and the
query handling in `website/search.py`.

The page is a plain GET form, so search works without JavaScript.
`public/js/search.js` fetches `?partial=1`, which returns only the results, and
swaps them in as you type. Filtered pages are `noindex`, and their canonical
link points at `/articles`. Each query string is its own CDN cache entry.

After changing the renderer, `scripts/render_all.py --apply` also refreshes
`body_text`, and with it the search index.

## Images

Originals live in a public Vercel Blob store, named
`images/<kind>/<slug>/<sha256-12>.<ext>`. The content hash makes each URL
immutable. On Vercel the `img_url` filter sends them through Vercel Image
Optimization (`/_vercel/image`, configured under `images` in `vercel.json`) for
resized AVIF/WebP copies. Locally that endpoint doesn't exist, so images load
straight from their Blob URLs and no Vercel service is needed.

Cover sizes are stored in `image_width` and `image_height`; inline images carry
theirs in the Markdown. Images uploaded through the admin keep
their file name: `images/article/<slug>/<name>-<sha256-12>.<ext>`. A new store means updating `remotePatterns` in
`vercel.json`.

The English articles deleted in #21 still had images in Blob, under
`images/article/<slug>/` for each slug in `RETIRED_ARTICLES`
(`website/views.py`). To remove them:

```bash
python scripts/retire_images.py --dry-run  # list, back up to backups/retired_images/
python scripts/retire_images.py --apply     # the same, then delete from Blob
```

`--apply` deletes nothing if any row still mentions one of the images, or if
any file is missing from the backup or differs from it.

## Deployment

Vercel deploys every push through its GitHub integration: `main` goes to
production, other branches to preview URLs. It detects the Flask app from
`app.py` with no build step. `vercel.json` pins the function to São Paulo
(`gru1`), next to the Supabase pooler, and keeps `public/`, `migrations/` and
`scripts/` out of the function bundle.

Project environment variables:

| Name | Value |
| --- | --- |
| `DATABASE_URL` | Supabase transaction pooler URI (port 6543) |
| `USE_TRANSACTION_POOLER` | `1` |
| `SITE_URL` | optional; defaults to the project's production domain |
| `BLOB_READ_WRITE_TOKEN` | Vercel Blob store token, set by connecting the store to the project; the admin uploads with it |
| `SECRET_KEY` | 32+ random bytes that sign the admin session, for Production and Preview. Without it the app won't start on Vercel |
| `PUBLISH_TOKEN_HASH` | SHA-256 of the token for `POST /api/articles`, for Production. Without it the endpoint refuses every request |
| `VERCEL_API_TOKEN` | token scoped to this project (vercel.com/account/tokens), so the admin can clear the CDN cache after a save. Also in the local `.env` |
| `VERCEL_PROJECT_ID` | Settings -> General -> Project ID. Also in the local `.env` |
| `VERCEL_TEAM_ID` | only for a token not scoped to a team or project |
| `GOOGLE_SITE_VERIFICATION` | optional, for Production: the `content` of Search Console's verification tag (see below) |

Pages are cached for 5 minutes by Vercel's CDN (`Vercel-CDN-Cache-Control`,
which never reaches the browser). Browsers get `max-age=0, must-revalidate`, so
they check every visit and usually get a 304. Every page carries
`Vercel-Cache-Tag: pages`, and the admin deletes that tag after each save
(`website/cache.py`), in production and preview, so changes are live at once. A
change made with SQL shows up within five minutes, or right away with the
admin's "Clear the site cache" button.

### Analytics

Vercel Web Analytics counts page views on the public pages (`base.html` loads
`/_vercel/insights/script.js` only when running on Vercel; the admin never
loads it). It sets no cookies and stores no personal data: each view records
the path, referrer, country, browser, OS and device type, and visitors are told
apart by a hash of the request that changes every day. Turn it on and read it
in the Vercel dashboard, under the project's Analytics tab. Script and beacon
are same-origin, so the Content Security Policy needs nothing extra.

### Search Console

Google Search Console shows which searches lead to the site, each page's
position and the pages Google hasn't indexed. When `GOOGLE_SITE_VERIFICATION`
is set, every public page carries `<meta name="google-site-verification">`.

1. In Search Console, add a **URL prefix** property for the production address
   (`SITE_URL`) and choose the **HTML tag** verification method.
2. Copy only the tag's `content` value into `GOOGLE_SITE_VERIFICATION` on
   Vercel (Production) and redeploy.
3. Press **Verify**. Keep the variable set afterwards: Google checks again now
   and then.
4. Under **Sitemaps**, submit `sitemap.xml` (`robots.txt` also points to it).
   It shows as read once Google fetches it, usually within a day.

A custom domain (#52) is a new property, verified the same way.
