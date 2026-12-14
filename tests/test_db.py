import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

import settings
import website.db
from website.db import (
    ARTICLE_WRITE_COLUMNS,
    CONTENT_COLUMNS,
    AdminUsers,
    ArticleAdmin,
    ContentRepository,
    build_conninfo,
)


class FakeResult:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0] if self.rows else None


class FakeConnection:
    """Records each statement so tests can inspect the SQL and its parameters."""

    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def execute(self, query, params=None):
        self.calls.append((query, params))
        return FakeResult(self.rows)

    def connection(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def connection(monkeypatch):
    fake = FakeConnection([{'slug': 'found'}])
    monkeypatch.setattr(website.db, 'get_pool', lambda: fake)
    return fake


def test_search_without_filters_still_leaves_hidden_and_scheduled_rows_out(
    connection,
):
    ContentRepository().search()

    query, params = connection.calls[0]
    assert 'WHERE NOT hidden AND created_at <= now() ORDER BY' in query
    assert query.endswith('ORDER BY created_at DESC LIMIT %s OFFSET %s')
    assert params == [50, 0]


def test_search_combines_kind_and_tag(connection):
    ContentRepository().search(kind='article', tag='physics', limit=3, offset=6)

    query, params = connection.calls[0]
    assert (
        'WHERE NOT hidden AND created_at <= now() AND kind = %s AND %s = ANY(tags)'
        in query
    )
    assert params == ['article', 'physics', 3, 6]


def test_values_never_reach_the_statement_text(connection):
    hostile = "x'; DROP TABLE content; --"

    ContentRepository().search(kind=hostile, tag=hostile)
    ContentRepository().get_by_slug(hostile, hostile)

    for query, params in connection.calls:
        assert 'DROP TABLE' not in query
        assert hostile in params


def test_get_by_slug_returns_the_row(connection):
    assert ContentRepository().get_by_slug('article', 'found') == {'slug': 'found'}
    assert connection.calls[0][1] == ('article', 'found')


def test_get_by_slug_returns_none_when_missing(connection):
    connection.rows = []

    assert ContentRepository().get_by_slug('article', 'missing') is None


def test_database_url_wins_over_individual_settings(monkeypatch):
    monkeypatch.setattr(settings, 'DATABASE_URL', 'postgresql://example/db')

    assert build_conninfo() == 'postgresql://example/db'


def test_conninfo_falls_back_to_individual_settings(monkeypatch):
    monkeypatch.setattr(settings, 'DATABASE_URL', None)
    monkeypatch.setattr(settings, 'DEFAULT_POSTGRES_HOST', 'db.local')
    monkeypatch.setattr(settings, 'DEFAULT_POSTGRES_PORT', 5433)

    conninfo = build_conninfo()

    assert 'host=db.local' in conninfo
    assert 'port=5433' in conninfo


def test_the_guard_stops_tests_reaching_the_real_database():
    with pytest.raises(pytest.fail.Exception):
        ContentRepository().search()


def test_adjacent_looks_both_ways_with_bound_parameters(connection):
    created_at = datetime(2024, 1, 1, tzinfo=UTC)

    result = ContentRepository().adjacent('article', created_at)

    (older, older_params), (newer, newer_params) = connection.calls
    assert 'created_at < %s ORDER BY created_at DESC LIMIT 1' in older
    assert 'created_at > %s ORDER BY created_at ASC LIMIT 1' in newer
    assert older_params == newer_params == ('article', created_at)
    assert set(result) == {'previous', 'next'}


def test_series_lists_visible_articles_in_their_order(connection):
    ContentRepository().series('fisica-basica')

    query, params = connection.calls[0]
    assert query.startswith('SELECT slug, title, series_order FROM content')
    assert (
        "kind = 'article' AND series = %s AND NOT hidden AND created_at <= now()"
        in query
    )
    assert query.endswith('ORDER BY series_order, created_at')
    assert params == ('fisica-basica',)


def test_pages_and_the_admin_read_the_series():
    assert {'series', 'series_order'} <= set(CONTENT_COLUMNS)
    assert 'series, series_order' in website.db._ADMIN_ARTICLE_COLUMNS


def test_pages_and_the_admin_read_the_video():
    assert 'video_url' in CONTENT_COLUMNS
    assert 'video_url' in website.db._ADMIN_ARTICLE_COLUMNS
    assert 'video_url' in website.db.ARTICLE_WRITE_COLUMNS


def test_body_md_stays_out_of_what_pages_read():
    assert 'body_md' not in CONTENT_COLUMNS
    assert {'body_html', 'has_math', 'toc', 'word_count', 'updated_at'} <= set(
        CONTENT_COLUMNS
    )


class SequencedConnection(FakeConnection):
    """Answers each statement with the next batch of rows."""

    def __init__(self, *batches):
        super().__init__([])
        self.batches = list(batches)

    def execute(self, query, params):
        self.calls.append((query, params))
        return FakeResult(self.batches.pop(0) if self.batches else [])


@pytest.fixture
def sequenced(monkeypatch):
    def install(*batches):
        fake = SequencedConnection(*batches)
        monkeypatch.setattr(website.db, 'get_pool', lambda: fake)
        return fake

    return install


def test_search_text_ranks_matches_and_asks_for_a_snippet(sequenced):
    fake = sequenced([{'slug': 'found'}])

    rows = ContentRepository().search_text('article', 'newton laws', limit=5)

    query, params = fake.calls[0]
    assert rows == [{'slug': 'found'}]
    assert len(fake.calls) == 1
    assert 'search @@ q.tsquery' in query
    assert 'ORDER BY ts_rank_cd(search, q.tsquery) DESC, created_at DESC' in query
    assert "ts_headline('public.portuguese_unaccent', coalesce(body_text, '')" in query
    assert "websearch_to_tsquery('public.portuguese_unaccent', %(head)s) && " in query
    assert "to_tsquery('public.portuguese_unaccent', %(prefix)s || ':*')" in query
    assert 'english' not in query
    assert 'ANY(tags)' not in query
    assert params['head'] == 'newton'
    assert params['prefix'] == 'laws'
    assert params['limit'] == 5


def test_search_text_or_before_the_last_word_widens_the_match(sequenced):
    fake = sequenced([{'slug': 'found'}])

    ContentRepository().search_text('article', 'newton or kinem')

    assert '%(head)s) || to_tsquery' in fake.calls[0][0]


def test_search_text_phrases_go_in_as_written(sequenced):
    fake = sequenced([{'slug': 'found'}])

    ContentRepository().search_text('article', '"design patterns"')

    query, params = fake.calls[0]
    assert 'to_tsquery(' not in query.replace('websearch_to_tsquery(', '')
    assert params['head'] == '"design patterns"'


def test_search_text_combines_with_a_tag(sequenced):
    fake = sequenced([{'slug': 'found'}])

    ContentRepository().search_text('article', 'newton', tag='physics')

    query, params = fake.calls[0]
    assert (
        'kind = %(kind)s AND NOT hidden AND created_at <= now() '
        'AND %(tag)s = ANY(tags) AND search @@' in query
    )
    assert params['tag'] == 'physics'


def test_search_text_falls_back_to_lookalike_titles(sequenced):
    fake = sequenced([], [{'slug': 'kinematics'}])

    rows = ContentRepository().search_text('article', 'kinmatics', tag='physics')

    fallback, params = fake.calls[1]
    assert rows == [{'slug': 'kinematics'}]
    assert (
        'extensions.word_similarity(lower(extensions.unaccent(%(query)s)), '
        'lower(extensions.unaccent(title))) > %(threshold)s'
    ) in fallback
    assert 'english' not in fallback
    assert '%(tag)s = ANY(tags)' in fallback
    assert 'NULL AS snippet' in fallback
    assert params['query'] == 'kinmatics'


def test_search_text_skips_the_fallback_past_the_first_page(sequenced):
    fake = sequenced([])

    assert ContentRepository().search_text('article', 'kinmatics', offset=50) == []
    assert len(fake.calls) == 1


@pytest.mark.parametrize(
    'hostile', ["x'; DROP TABLE content; --", r'back\slash', '100% \' " :* & | !']
)
def test_search_text_binds_every_value(sequenced, hostile):
    fake = sequenced([], [])

    ContentRepository().search_text(hostile, hostile, tag=hostile)

    for query, params in fake.calls:
        assert hostile not in query
        assert 'DROP TABLE' not in query
        assert params['query'] == hostile
        assert params['tag'] == hostile


def every_public_query(repository: ContentRepository) -> None:
    repository.search()
    repository.search(kind='article', tag='physics')
    repository.tags('article')
    repository.get_by_slug('article', 's')
    repository.adjacent('article', datetime(2024, 1, 1, tzinfo=UTC))
    repository.series('fisica-basica')


def test_every_public_query_leaves_hidden_and_scheduled_rows_out(connection):
    connection.rows = [{'tag': 'physics', 'slug': 'found'}]
    every_public_query(ContentRepository())

    assert len(connection.calls) == 7
    for query, _params in connection.calls:
        assert 'NOT hidden AND created_at <= now()' in query


def test_both_search_queries_leave_hidden_and_scheduled_rows_out(sequenced):
    fake = sequenced([], [])

    ContentRepository().search_text('article', 'kinmatics')

    assert len(fake.calls) == 2
    for query, _params in fake.calls:
        assert 'NOT hidden AND created_at <= now()' in query


def test_tags_are_distinct_and_sorted_in_sql(connection):
    connection.rows = [{'tag': 'computer science'}, {'tag': 'physics'}]

    assert ContentRepository().tags('article') == ['computer science', 'physics']
    query, params = connection.calls[0]
    assert 'SELECT DISTINCT unnest(tags) AS tag' in query
    assert query.endswith('ORDER BY tag')
    assert params == ('article',)


# Admin


def test_admin_user_lookup_compares_lock_times_in_the_database(connection):
    AdminUsers().get('joao')

    query, params = connection.calls[0]
    assert 'locked_until > now()' in query
    assert params == ('joao',)


def test_a_failed_login_is_counted_in_one_statement(connection):
    AdminUsers().record_failure(3, max_attempts=5, lock_minutes=15)

    [(query, params)] = connection.calls
    assert query.lstrip().startswith('UPDATE admin_users')
    assert 'make_interval(mins => %(minutes)s)' in query
    assert params == {'id': 3, 'max': 5, 'minutes': 15}


def test_saving_an_admin_resets_the_lock(connection):
    AdminUsers().save('joao', 'scrypt:hash')

    query, params = connection.calls[0]
    assert 'ON CONFLICT (username) DO UPDATE' in query
    assert 'locked_until = NULL' in query
    assert params == {'username': 'joao', 'hash': 'scrypt:hash'}


def article_fields(**overrides) -> dict:
    return {
        'title': 'T',
        'slug': 's',
        'description': '',
        'tags': ['physics'],
        'image_url': None,
        'image_width': None,
        'image_height': None,
        'body_md': '# T',
        'body_html': '<h1>T</h1>',
        'has_math': False,
        'toc': [{'id': 'a', 'text': 'A', 'level': 2}],
        'word_count': 1,
        'body_text': 'T',
        'series': 'fisica-basica',
        'series_order': 2,
        'video_url': None,
        'created_at': datetime(2026, 11, 2, 12, tzinfo=UTC),
    } | overrides


def test_create_writes_the_render_but_never_search_or_content(connection):
    connection.rows = [{'id': 21}]

    assert ArticleAdmin().create(article_fields()) == 21

    query, params = connection.calls[0]
    columns = query[query.index('(') + 1 : query.index(')')]
    assert [c.strip() for c in columns.split(',')] == [
        'kind',
        *ARTICLE_WRITE_COLUMNS,
        'updated_at',
    ]
    assert 'search' not in columns
    assert "VALUES ('article'" in query
    assert params['toc'].obj == [{'id': 'a', 'text': 'A', 'level': 2}]


def test_update_never_dates_updated_at_before_publishing(connection):
    ArticleAdmin().update(4, article_fields())

    query, params = connection.calls[0]
    assert 'body_text = %(body_text)s' in query
    assert 'series = %(series)s, series_order = %(series_order)s' in query
    assert 'updated_at = greatest(now(), %(created_at)s)' in query
    assert "WHERE kind = 'article' AND id = %(id)s" in query
    assert ' search ' not in query
    assert params['id'] == 4


@pytest.mark.parametrize('extra', [{'search': 'x'}, {'content': 'x'}])
def test_unexpected_article_fields_are_refused(connection, extra):
    with pytest.raises(ValueError):
        ArticleAdmin().create(article_fields(**extra))

    assert connection.calls == []


def test_slug_check_skips_the_article_being_edited(connection):
    ArticleAdmin().slug_taken('s', exclude_id=4)

    query, params = connection.calls[0]
    assert 'id IS DISTINCT FROM %s' in query
    assert params == ('s', 4)


def test_admin_values_never_reach_the_statement_text(connection):
    hostile = "x'; DROP TABLE content; --"

    AdminUsers().get(hostile)
    AdminUsers().save(hostile, hostile)
    ArticleAdmin().slug_taken(hostile)
    ArticleAdmin().get_by_slug(hostile)
    ArticleAdmin().update(1, article_fields(title=hostile, slug=hostile))

    for query, _ in connection.calls:
        assert 'DROP TABLE' not in query


def test_hiding_only_touches_articles_and_never_updated_at(connection):
    ArticleAdmin().set_hidden(9, True)

    query, params = connection.calls[0]
    assert query == "UPDATE content SET hidden = %s WHERE kind = 'article' AND id = %s"
    assert params == (True, 9)


def test_admin_reads_include_hidden_rows_and_say_which(connection):
    ArticleAdmin().rows()
    ArticleAdmin().get(9)
    ArticleAdmin().get_by_slug('s')

    for query, _params in connection.calls:
        assert 'hidden' in query
        assert 'NOT hidden' not in query


def test_delete_only_touches_articles(connection):
    ArticleAdmin().delete(9)

    query, params = connection.calls[0]
    assert query == "DELETE FROM content WHERE kind = 'article' AND id = %s"
    assert params == (9,)


MIGRATION_009 = (
    Path(__file__).resolve().parent.parent / 'migrations' / '009_search_portuguese.sql'
)


def test_migration_009_indexes_in_portuguese_without_accents():
    sql = MIGRATION_009.read_text(encoding='utf-8')

    assert 'create extension if not exists unaccent with schema extensions' in sql
    assert 'create text search configuration public.portuguese_unaccent' in sql
    assert '(copy = pg_catalog.portuguese)' in sql
    # Line breaks and indentation don't matter, and git may turn LF into CRLF.
    flat = ' '.join(sql.split())
    assert (
        'alter mapping for word, hword, hword_part '
        'with extensions.unaccent, portuguese_stem'
    ) in flat
    assert 'drop column if exists search' in sql
    weights = re.findall(
        r"setweight\(to_tsvector\('public\.portuguese_unaccent', (.+?)\), '([A-D])'\)",
        sql,
    )
    assert weights == [
        ("coalesce(title, '')", 'A'),
        ("coalesce(description, '')", 'B'),
        ('content_tags_text(tags)', 'B'),
        ("coalesce(body_text, '')", 'C'),
    ]
    assert 'create index if not exists content_search_idx' in sql
    assert "'english'" not in sql


MIGRATION_010 = MIGRATION_009.with_name('010_series.sql')


def test_migration_010_only_adds_the_series_columns():
    flat = ' '.join(MIGRATION_010.read_text(encoding='utf-8').lower().split())

    assert 'alter table content add column if not exists series text;' in flat
    assert 'add column if not exists series_order integer;' in flat
    assert 'check (series_order > 0)' in flat
    assert (
        'create index if not exists content_series_idx on content (series, series_order)'
        in flat
    )
    statements = [line for line in flat.split(';') if 'drop' in line]
    assert statements == []


MIGRATION_011 = MIGRATION_009.with_name('011_article_video.sql')


def test_migration_011_only_adds_the_video_column():
    flat = ' '.join(MIGRATION_011.read_text(encoding='utf-8').lower().split())

    assert 'alter table content add column if not exists video_url text;' in flat
    assert 'content_video_url_youtube' in flat
    statements = [line for line in flat.split(';') if 'drop' in line]
    assert statements == []
