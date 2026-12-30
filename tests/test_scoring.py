import pytest

from decompweb import claims, db, ingest, scoring
from decompweb.scoring import awards_for, value

from .conftest import GAME, fn, payload, sha


def test_value_has_a_floor_for_tiny_functions():
    assert value(1) == 4
    assert value(7) == 4
    assert value(8) == 8
    assert value(184) == 184


@pytest.mark.parametrize('best, new, expected', [
    ('todo', 'matched', [('matched', 100)]),
    ('partial', 'matched', [('matched', 100)]),
    ('todo', 'effective', [('effective', 50)]),
    ('effective', 'matched', [('matched', 50)]),
    ('matched', 'matched', []),
    ('matched', 'effective', []),
    ('effective', 'effective', []),
    ('todo', 'partial', []),
    ('todo', 'stub', []),
])
def test_awards_for(best, new, expected):
    assert awards_for(100, best, new) == expected


@pytest.fixture
def conn(settings):
    db.init(settings)
    c = db.connect(settings.db_path)
    yield c
    c.close()


def points(conn):
    return {r['login']: round(r['p'], 2) for r in
            conn.execute('SELECT login, SUM(points) p FROM awards GROUP BY login')}


def test_first_match_earns_full_value_once(conn):
    ingest.store(conn, payload([fn(0x401000, 100, 'matched', 1.0), fn(0x401100, 50)], commit=sha(1)), GAME)
    ingest.store(conn, payload([fn(0x401000, 100, 'matched', 1.0), fn(0x401100, 50)], commit=sha(2),
                               contributors=['bob']), GAME)
    assert points(conn) == {'alice': 100}


def test_effective_then_matched_splits_between_prs(conn):
    ingest.store(conn, payload([fn(0x401000, 100, 'effective', 0.9)], commit=sha(1), contributors=['alice']), GAME)
    ingest.store(conn, payload([fn(0x401000, 100, 'matched', 1.0)], commit=sha(2), contributors=['bob']), GAME)
    assert points(conn) == {'alice': 50, 'bob': 50}


def test_regression_keeps_points_and_rematch_earns_nothing(conn):
    ingest.store(conn, payload([fn(0x401000, 100, 'matched', 1.0)], commit=sha(1)), GAME)
    ingest.store(conn, payload([fn(0x401000, 100, 'partial', 0.8)], commit=sha(2), contributors=['bob']), GAME)
    ingest.store(conn, payload([fn(0x401000, 100, 'matched', 1.0)], commit=sha(3), contributors=['carol']), GAME)
    assert points(conn) == {'alice': 100}
    row = conn.execute('SELECT status, best_status FROM functions').fetchone()
    assert (row['status'], row['best_status']) == ('matched', 'matched')
    assert conn.execute('SELECT COUNT(*) FROM changes').fetchone()[0] == 3


def test_points_are_split_between_coauthors_and_bots_get_nothing(conn):
    ingest.store(conn, payload([fn(0x401000, 90, 'matched', 1.0)], commit=sha(1),
                               contributors=['alice', 'Bob', 'bob', 'dependabot[bot]', 'carol']), GAME)
    assert points(conn) == {'alice': 30, 'Bob': 30, 'carol': 30}


def test_ai_assistants_get_nothing(conn):
    ingest.store(conn, payload([fn(0x401000, 90, 'matched', 1.0)], commit=sha(1),
                               contributors=['alice', 'Copilot', 'claude']), GAME)
    assert points(conn) == {'alice': 90}
    assert [r['login'] for r in conn.execute('SELECT login FROM ingest_contributors')] == ['alice']


def test_points_ai_assistants_already_have_go_to_the_people(conn, settings, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(scoring, 'AI_LOGINS', frozenset())
        ingest.store(conn, payload([fn(0x401000, 24, 'matched', 1.0), fn(0x401100, 126, 'effective', 0.9)],
                                   commit=sha(1), contributors=['alice', 'Copilot']), GAME)
        ingest.store(conn, payload([fn(0x401000, 24, 'matched', 1.0), fn(0x401100, 126, 'matched', 1.0)],
                                   commit=sha(2), contributors=['bob', 'carol', 'Copilot']), GAME)
        ingest.store(conn, payload([fn(0x401000, 24, 'matched', 1.0), fn(0x401100, 126, 'matched', 1.0),
                                    fn(0x401200, 50, 'matched', 1.0)],
                                   commit=sha(3), contributors=['Copilot']), GAME)
    assert points(conn)['Copilot'] == 43.5 + 21 + 50
    for _ in range(2):  # the second start changes nothing
        db.init(settings)
        assert points(conn) == {'alice': 87, 'bob': 31.5, 'carol': 31.5}
        assert conn.execute("SELECT 1 FROM ingest_contributors WHERE login = 'copilot'").fetchone() is None


def test_no_contributors_means_no_points_but_progress_counts(conn):
    result = ingest.store(conn, payload([fn(0x401000, 90, 'matched', 1.0)], commit=sha(1), contributors=[]), GAME)
    assert result['status'] == 'stored'
    assert points(conn) == {}
    assert conn.execute('SELECT best_status FROM functions').fetchone()[0] == 'matched'


def test_duplicate_commit_is_ignored(conn):
    body = payload([fn(0x401000, 90, 'matched', 1.0)], commit=sha(1))
    assert ingest.store(conn, body, GAME)['status'] == 'stored'
    assert ingest.store(conn, body, GAME)['status'] == 'duplicate'
    assert points(conn) == {'alice': 90}


def test_matching_releases_the_claim(conn):
    ingest.store(conn, payload([fn(0x401000, 90)], commit=sha(1)), GAME)
    claims.claim(conn, 'bob', 0x401000)
    ingest.store(conn, payload([fn(0x401000, 90, 'matched', 1.0)], commit=sha(2)), GAME)
    row = conn.execute('SELECT released_at, release_reason FROM claims').fetchone()
    assert row['released_at'] and row['release_reason'] == 'matched'


def test_functions_that_leave_the_inventory_are_removed(conn):
    ingest.store(conn, payload([fn(0x401000, 90), fn(0x401100, 10)], commit=sha(1)), GAME)
    claims.claim(conn, 'bob', 0x401100)
    result = ingest.store(conn, payload([fn(0x401000, 90)], commit=sha(2)), GAME)
    assert result['removed'] == 1
    assert [r[0] for r in conn.execute('SELECT address FROM functions')] == [0x401000]
    assert conn.execute('SELECT release_reason FROM claims').fetchone()[0] == 'removed'


@pytest.mark.parametrize('bad', [
    {},
    {'commit': 'xyz', 'progress': {'functions': [fn(1, 1)]}},
    payload([], commit=sha(1)),
    payload([{'address': '401000', 'size': 1, 'status': 'todo'}], commit=sha(1)),
    payload([fn(0x401000, 0)], commit=sha(1)),
    payload([{**fn(0x401000, 5), 'status': 'done'}], commit=sha(1)),
    {**payload([fn(0x401000, 5)], commit=sha(1)), 'pr': {'number': 'one'}},
    {**payload([fn(0x401000, 5)], commit=sha(1)), 'contributors': 'alice'},
])
def test_invalid_payloads_are_rejected(conn, bad):
    with pytest.raises(ingest.InvalidPayload):
        ingest.store(conn, bad, GAME)
    assert conn.execute('SELECT COUNT(*) FROM ingests').fetchone()[0] == 0
