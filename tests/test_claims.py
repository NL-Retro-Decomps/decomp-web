import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest

from decompweb import claims, clock, db, ingest

from .conftest import GAME, fn, payload, sha

FIRST = 0x401000
MATCHED = 0x409000


def at(n):
    return FIRST + 0x10 * n


@pytest.fixture
def conn(settings):
    db.init(settings)
    c = db.connect(settings.db_path)
    ingest.store(c, payload([fn(at(i), 20 + i) for i in range(260)] + [fn(MATCHED, 30, 'matched', 1.0)],
                            commit=sha(1)), GAME)
    yield c
    c.close()


def take(conn, login, *numbers, **kw):
    return claims.claim(conn, login, [{'functions': [at(n) for n in numbers]}], **kw)[0]


def held(conn, login=None):
    return sorted((f['address'] - FIRST) // 0x10 for c in claims.open_claims(conn, login) for f in c['functions'])


def reason(conn, claim_id):
    return conn.execute('SELECT release_reason FROM claims WHERE id = ?', (claim_id,)).fetchone()[0]


def test_a_claim_takes_everything_or_nothing(conn):
    take(conn, 'alice', 3)
    with pytest.raises(claims.ClaimError, match='alice is already working') as e:
        claims.claim(conn, 'bob', [{'functions': [at(1)]}, {'functions': [at(2), at(3)]}])
    assert [(c['address'], c['login']) for c in e.value.conflicts] == [(at(3), 'alice')]
    assert held(conn, 'bob') == []
    with pytest.raises(claims.ClaimError, match='already in your claim'):
        take(conn, 'ALICE', 3)


def test_a_range_takes_what_still_needs_work(conn):
    claims.claim(conn, 'alice', [{'range': (at(258), MATCHED)}])
    assert held(conn) == [258, 259]
    with pytest.raises(claims.ClaimError, match='no function left'):
        claims.claim(conn, 'bob', [{'range': (MATCHED, MATCHED)}])


def test_matched_and_unknown_functions_cannot_be_claimed(conn):
    with pytest.raises(claims.ClaimError, match='already matches'):
        claims.claim(conn, 'alice', [{'functions': [MATCHED]}])
    with pytest.raises(claims.ClaimError, match='not in the inventory'):
        claims.claim(conn, 'alice', [{'functions': [0x499999]}])


def test_limits_of_claims_and_functions(conn):
    for i in range(claims.MAX_BLOCKS):
        take(conn, 'alice', i)
    with pytest.raises(claims.ClaimError, match=f'{claims.MAX_BLOCKS} claims at a time'):
        take(conn, 'alice', 50)
    claims.claim(conn, 'bob', [{'range': (at(10), at(8 + claims.MAX_FUNCTIONS))}])
    assert len(held(conn, 'bob')) == claims.MAX_FUNCTIONS - 1
    with pytest.raises(claims.ClaimError, match=f'{claims.MAX_FUNCTIONS} functions'):
        take(conn, 'bob', 3, 4)
    take(conn, 'bob', 3)


def test_a_source_file_has_one_owner_and_a_header_several(conn):
    claims.claim(conn, 'alice', [{'file': 'src/car.cpp', 'functions': [at(1), MATCHED, 0x499999]}, {'file': 'src/car.h'}])
    assert held(conn, 'alice') == [1]
    with pytest.raises(claims.ClaimError, match='alice is already working on SRC/car.cpp'):
        claims.claim(conn, 'bob', [{'file': 'SRC/car.cpp'}])
    with pytest.raises(claims.ClaimError, match='alice is already working'):
        take(conn, 'bob', 1)
    bob = claims.claim(conn, 'bob', [{'file': 'src/car.h'}])[0]
    assert claims.open_claims(conn, ids=[bob])[0]['shared_with'] == ['alice']
    assert [c['shared_with'] for c in claims.open_claims(conn, 'alice') if c['file'] == 'src/car.h'] == [['bob']]
    with pytest.raises(claims.ClaimError, match='already in your claim'):
        claims.claim(conn, 'bob', [{'file': 'src/car.h'}])


def test_a_claim_lasts_a_day_and_can_be_renewed(conn):
    a, b = take(conn, 'alice', 1), take(conn, 'alice', 2)
    week = take(conn, 'alice', 3, hours=claims.MAX_HOURS)
    clock.advance(timedelta(hours=23))
    assert claims.renew(conn, 'alice', [a]) == [a]
    clock.advance(timedelta(hours=2))
    claims.expire(conn)
    assert held(conn) == [1, 3] and reason(conn, b) == 'expired'
    take(conn, 'bob', 2)
    before = claims.open_claims(conn, ids=[week])[0]['expires_at']
    claims.renew(conn, 'alice')
    assert claims.open_claims(conn, ids=[week])[0]['expires_at'] == before  # never sooner
    with pytest.raises(claims.ClaimError, match='already ended'):
        claims.renew(conn, 'alice', [b])


def test_nobody_touches_the_claim_of_someone_else(conn):
    a, b = take(conn, 'alice', 1), take(conn, 'bob', 2)
    for action in (claims.release, claims.renew):
        with pytest.raises(claims.ClaimError, match='belongs to alice') as e:
            action(conn, 'bob', [b, a])
        assert e.value.status == 403
    assert held(conn) == [1, 2]  # bob's own one, in the same call, stayed too
    assert claims.release(conn, 'bob') == [b]
    assert claims.release_as_admin(conn, a, 'boss') == 'alice'
    assert reason(conn, a) == 'released by admin boss' and held(conn) == []
    take(conn, 'bob', 1)


def test_a_claim_ends_when_its_last_function_matches_or_is_gone(conn):
    a = take(conn, 'alice', 1, 2)
    gone = take(conn, 'alice', 3)
    file = claims.claim(conn, 'alice', [{'file': 'src/new.cpp'}])[0]
    build = [fn(at(1), 21, 'matched', 1.0), fn(at(2), 22)]
    ingest.store(conn, payload(build, commit=sha(2)), GAME)
    assert held(conn) == [2] and reason(conn, a) is None and reason(conn, gone) == 'removed'
    ingest.store(conn, payload([fn(at(1), 21, 'matched', 1.0), fn(at(2), 22, 'matched', 1.0)], commit=sha(3)), GAME)
    assert reason(conn, a) == 'matched' and reason(conn, file) is None


def together(settings, people, action):
    """Run action(conn, login) for everyone at the same moment; the results, or the error."""
    start = Barrier(len(people))

    def one(login):
        c = db.connect(settings.db_path)
        try:
            start.wait()
            return action(c, login)
        except claims.ClaimError as e:
            return e
        finally:
            c.close()
    with ThreadPoolExecutor(len(people)) as pool:
        return list(pool.map(one, people))


def test_claims_at_the_same_moment(conn, settings):
    people = [f'p{i}' for i in range(8)]
    for n in range(10):
        results = together(settings, people, lambda c, login: take(c, login, n, 100 + n))
        assert sum(not isinstance(r, Exception) for r in results) == 1
        claims.release_as_admin(conn, next(r for r in results if not isinstance(r, Exception)), 'boss')
    # one person from several computers doesn't get past the limit
    numbers = iter(range(8))
    results = together(settings, ['alice'] * 8, lambda c, login: take(c, login, next(numbers)))
    assert sum(not isinstance(r, Exception) for r in results) == claims.MAX_BLOCKS


def test_free_functions_at_the_same_moment_differ(conn, settings):
    people = [f'p{i}' for i in range(8)]
    any_open = [{'status': 'open'}]
    results = together(settings, people, lambda c, login: claims.claim_free(c, login, 5, any_open))
    assert all(not isinstance(r, Exception) for r in results)
    assert held(conn) == list(range(40))  # 40 different ones, the smallest
    with pytest.raises(claims.ClaimError, match='No unclaimed function'):
        claims.claim_free(conn, 'alice', 1, [{'status': 'open', 'min_size': 10_000}])


OLD_TABLE = """
CREATE TABLE claims (
    id INTEGER PRIMARY KEY, address INTEGER NOT NULL, login TEXT NOT NULL COLLATE NOCASE, created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL, released_at TEXT, release_reason TEXT);
CREATE UNIQUE INDEX claims_one_open ON claims(address) WHERE released_at IS NULL;
CREATE INDEX claims_login ON claims(login) WHERE released_at IS NULL;
"""


def test_existing_claims_move_along(conn, settings):
    conn.executescript('DROP TABLE claim_functions; DROP TABLE claims;' + OLD_TABLE)

    def day(n):
        return clock.iso(clock.now() + timedelta(days=n))
    rows = [(1, at(1), 'alice', day(-3), day(4), None, None), (2, at(2), 'Alice', day(-1), day(6), None, None),
            (3, at(3), 'bob', day(-2), day(5), None, None), (4, at(4), 'bob', day(-9), day(-2), None, None),
            (5, at(1), 'bob', day(-8), day(-1), day(-5), 'released')]
    conn.executemany('INSERT INTO claims VALUES (?, ?, ?, ?, ?, ?, ?)', rows)
    conn.close()
    db.init(settings)
    db.init(settings)  # a second start changes nothing
    c = db.connect(settings.db_path)
    alice, = claims.open_claims(c, 'alice')
    assert (alice['id'], alice['created_at'], alice['expires_at']) == (1, day(-3), day(6))
    assert held(c, 'alice') == [1, 2] and held(c, 'bob') == [3]
    assert [tuple(r) for r in c.execute('SELECT id, login, release_reason FROM claims WHERE released_at IS NOT NULL')] \
        == [(4, 'bob', 'expired'), (5, 'bob', 'released')]
    assert not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'claims_before'").fetchone()
    with pytest.raises(sqlite3.IntegrityError):  # the guard is there too
        c.execute('INSERT INTO claim_functions (claim_id, address) VALUES (3, ?)', (at(1),))
