-- Drops the legacy HTML column, which nothing reads since every article moved to
-- body_md and body_html, and the copies of the table that earlier scripts and
-- migrations left behind. The copies hold the old column too.
--
-- Unlike the other migrations, run this one AFTER its code is live: the code
-- before it still selects `content`. Back up the table first, as this can't be
-- undone.
--
-- Safe to run more than once.

alter table content drop column if exists content;

drop table if exists content_backup_007;
drop table if exists content_backup_20261101;
drop table if exists content_backup_20261103;
drop table if exists content_backup_20261108;
