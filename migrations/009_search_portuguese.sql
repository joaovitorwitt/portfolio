-- Full-text search in Portuguese, ignoring accents.
--
-- BACK UP FIRST: this drops and rebuilds the generated `search` column.
--   create table content_backup_<yyyymmdd> as table content;
--   alter table content_backup_<yyyymmdd> enable row level security;
-- No data is lost: `search` is generated from the other columns.
--
-- 005 indexed everything with the `english` configuration, but the articles are
-- in Portuguese: words weren't reduced to their stems ("primo" missed "primos"),
-- Portuguese stop words were indexed, and "fisica" missed "física".
-- portuguese_unaccent strips the accents and then stems in Portuguese.
--
-- website/db.py names the same configuration for the query and the snippet.
-- Code from before this migration still works against it, and the other way
-- round: both just match worse. Run it before the code that depends on it.
--
-- Supabase keeps extensions in their own schema, hence the qualified names.
--
-- Safe to run more than once.

create extension if not exists unaccent with schema extensions;

do $$
begin
    if not exists (
        select 1 from pg_ts_config
        where cfgname = 'portuguese_unaccent'
            and cfgnamespace = 'public'::regnamespace
    ) then
        create text search configuration public.portuguese_unaccent
            (copy = pg_catalog.portuguese);
    end if;
end
$$;

-- asciiword and asciihword have no accents to strip, so they keep the copied
-- mapping straight to portuguese_stem.
alter text search configuration public.portuguese_unaccent
    alter mapping for word, hword, hword_part
    with extensions.unaccent, portuguese_stem;

-- A configuration named as a constant keeps to_tsvector immutable, which a
-- generated column requires. Dropping the column drops its index with it.
alter table content drop column if exists search;

alter table content add column search tsvector
    generated always as (
        setweight(to_tsvector('public.portuguese_unaccent', coalesce(title, '')), 'A') ||
        setweight(to_tsvector('public.portuguese_unaccent', coalesce(description, '')), 'B') ||
        setweight(to_tsvector('public.portuguese_unaccent', content_tags_text(tags)), 'B') ||
        setweight(to_tsvector('public.portuguese_unaccent', coalesce(body_text, '')), 'C')
    ) stored;

create index if not exists content_search_idx on content using gin (search);
