-- Hiding an article takes it off every public page (lists, search, tags,
-- previous/next, RSS, sitemap, and its own URL answers 404) while the row stays,
-- so it can be shown again from the admin. Hiding isn't an edit, so updated_at
-- doesn't change.
--
-- Every existing row starts visible. Row level security (003a) already keeps the
-- REST API out, so a hidden row can't be read there either.
--
-- Safe to run more than once.

alter table content add column if not exists hidden boolean not null default false;
