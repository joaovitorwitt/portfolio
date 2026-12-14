-- The YouTube video made from an article, from the `video` front matter field
-- of the articles repository, stored as https://www.youtube.com/watch?v=<id>.
--
-- BACK UP FIRST:
--   create table content_backup_<yyyymmdd> as table content;
--   alter table content_backup_<yyyymmdd> enable row level security;
--
-- Only adds: the column is nullable, and existing rows stay without a video
-- until they are saved again with `video:` or filled in by hand.
--
-- website/db.py reads the column on every public page, so this has to run
-- before the code that depends on it.
--
-- Safe to run more than once.

alter table content add column if not exists video_url text;

do $$
begin
    if not exists (
        select 1 from pg_constraint where conname = 'content_video_url_youtube'
    ) then
        alter table content add constraint content_video_url_youtube
            check (video_url ~ '^https://www\.youtube\.com/watch\?v=[A-Za-z0-9_-]{11}$');
    end if;
end
$$;
