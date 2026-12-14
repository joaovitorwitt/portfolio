-- The series an article belongs to and its place in it, from the `serie` and
-- `ordem` front matter fields of the articles repository.
--
-- BACK UP FIRST:
--   create table content_backup_<yyyymmdd> as table content;
--   alter table content_backup_<yyyymmdd> enable row level security;
--
-- Only adds: both columns are nullable, and existing rows stay without a series
-- until they are saved again or filled in by hand.
--
-- website/db.py reads both columns on every public page, so this has to run
-- before the code that depends on it.
--
-- Safe to run more than once.

alter table content add column if not exists series text;
alter table content add column if not exists series_order integer;

do $$
begin
    if not exists (
        select 1 from pg_constraint where conname = 'content_series_order_positive'
    ) then
        alter table content add constraint content_series_order_positive
            check (series_order > 0);
    end if;
end
$$;

create index if not exists content_series_idx on content (series, series_order);
