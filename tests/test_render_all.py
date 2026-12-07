from psycopg.types.json import Jsonb

import website.db
from scripts import render_all
from website.db import ContentMarkdown
from website.markdown import render


def test_render_all_only_plans_rows_that_changed():
    current = render('Same.')
    rows = [
        {
            'id': 1,
            'slug': 'same',
            'body_md': 'Same.',
            'body_html': current.html,
            'has_math': current.has_math,
            'toc': current.toc,
            'word_count': current.word_count,
            'body_text': current.text,
        },
        {
            'id': 2,
            'slug': 'stale',
            'body_md': 'Fresh words.',
            'body_html': '<p>Old.</p>',
            'has_math': False,
            'toc': [],
            'word_count': 1,
            'body_text': 'Old.',
        },
    ]

    updates = render_all.plan_updates(rows)

    assert [update['slug'] for update in updates] == ['stale']
    assert updates[0]['word_count'] == 2
    assert updates[0]['body_text'] == 'Fresh words.'


def test_render_all_fills_a_missing_body_text():
    current = render('Same words.')
    row = {
        'id': 1,
        'slug': 'unindexed',
        'body_md': 'Same words.',
        'body_html': current.html,
        'has_math': current.has_math,
        'toc': current.toc,
        'word_count': current.word_count,
        'body_text': None,
    }

    updates = render_all.plan_updates([row])

    assert [update['body_text'] for update in updates] == ['Same words.']


class RecordingConnection:
    def __init__(self):
        self.calls = []

    def execute(self, query, params=None):
        self.calls.append((query, params))

    def connection(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_applying_backs_up_first_and_leaves_content_and_updated_at_alone(monkeypatch):
    fake = RecordingConnection()
    monkeypatch.setattr(website.db, 'get_pool', lambda: fake)
    row = {
        'id': 1,
        'slug': 'x',
        'body_md': 'md',
        'body_html': 'html',
        'has_math': False,
        'toc': [{'level': 2, 'id': 'a', 'text': 'A'}],
        'word_count': 1,
        'body_text': 'text',
    }

    ContentMarkdown().apply([row], 'content_backup_test')

    create, enable, update = fake.calls
    assert 'CREATE TABLE IF NOT EXISTS' in str(create[0])
    assert 'ENABLE ROW LEVEL SECURITY' in str(enable[0])
    assert 'UPDATE content' in update[0]
    assert 'updated_at' not in update[0]
    assert ' content =' not in update[0]
    assert isinstance(update[1]['toc'], Jsonb)
    assert 'body_text = %(body_text)s' in update[0]
