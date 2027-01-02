"""Claims: "I'm working on this", so two people don't do the same work.

Claims are advisory. They don't block anyone's pull request or change scoring. People and their
assistants make them through the API (/api/claims) with a token from the website; the website shows them.

One claim is a block: functions, a source file, or a file with the functions in it. A function or a
source file has one owner. Headers can have several, and every answer names the others.

A claim ends when its time is up, when its owner or an admin releases it, or when every function in it
matches or left the inventory. While its pull request is open (pulls.py) it does not end by time.
"""
import re
import sqlite3
from datetime import timedelta

from . import clock, db, queries

HOURS = 24              # how long a claim lasts unless asked otherwise
MAX_HOURS = 7 * 24
MAX_BLOCKS = 3          # open claims of one person
MAX_FUNCTIONS = 200     # functions in all open claims of one person
PULLS_STALE = timedelta(minutes=30)  # without an answer from GitHub for this long, claims with a pull request stay
HEADERS = ('.h', '.hh', '.hpp', '.inl', '.inc')
FILE_RE = re.compile(r'^(?!.*(?:^|/)\.{1,2}(?:/|$))[\w.+-][\w.+ -]*(?:/[\w.+-][\w.+ -]*)*\.\w+$', re.ASCII)
BRANCH_RE = re.compile(r'^[^\s\x00-\x1f]{1,200}$')


class ClaimError(Exception):
    """status is the HTTP status for the API; conflicts says what others have."""

    def __init__(self, message, status=409, conflicts=()):
        super().__init__(message)
        self.status, self.conflicts = status, list(conflicts)


# --- ending claims -------------------------------------------------------------

def _end(conn, ids, reason, at=None) -> None:
    """End whole claims, with every function still open in them. Inside a transaction."""
    at = at or clock.iso(clock.now())
    for i in ids:
        conn.execute('UPDATE claim_functions SET ended_at = ? WHERE claim_id = ? AND ended_at IS NULL', (at, i))
        conn.execute('UPDATE claims SET released_at = ?, release_reason = ? WHERE id = ? AND released_at IS NULL',
                     (at, reason, i))


def _expired(conn) -> list:
    """Open claims whose time is up. Those with a pull request wait while GitHub can't be asked about it."""
    now = clock.now()
    checked = db.get_meta(conn, 'pulls_checked_at')
    stale = not checked or clock.parse(checked) < now - PULLS_STALE
    return conn.execute('SELECT id, expires_at FROM claims WHERE released_at IS NULL AND expires_at <= ?'
                        + (' AND pull IS NULL' if stale else ''), (clock.iso(now),)).fetchall()


def _expire(conn) -> None:
    for c in _expired(conn):
        _end(conn, [c['id']], 'expired', c['expires_at'])


def expire(conn) -> None:
    if _expired(conn):  # most page views have nothing to write
        with db.transaction(conn):
            _expire(conn)


def settle(conn) -> None:
    """After a build of main: let go of functions that left the inventory or match. Inside a transaction."""
    now = clock.iso(clock.now())
    for reason, gone in (('removed', 'address NOT IN (SELECT address FROM functions)'),
                         ('matched', "address IN (SELECT address FROM functions WHERE status = 'matched')")):
        touched = [r[0] for r in conn.execute(
            f'SELECT DISTINCT claim_id FROM claim_functions WHERE ended_at IS NULL AND {gone}')]
        conn.execute(f'UPDATE claim_functions SET ended_at = ? WHERE ended_at IS NULL AND {gone}', (now,))
        _end(conn, [i for i in touched if not conn.execute(
            'SELECT 1 FROM claim_functions WHERE claim_id = ? AND ended_at IS NULL', (i,)).fetchone()], reason, now)


# --- reading -------------------------------------------------------------------

def is_header(path) -> bool:
    return path.lower().endswith(HEADERS)


def open_claims(conn, login=None, ids=None) -> list[dict]:
    """Open claims, newest first, each with its functions and, for a header, who else has it."""
    claims = [dict(c, functions=[], shared_with=[]) for c in conn.execute(
        'SELECT * FROM claims WHERE released_at IS NULL ORDER BY created_at DESC, id DESC')]
    by_id = {c['id']: c for c in claims}
    by_file = {}
    for c in claims:
        if c['file']:
            by_file.setdefault(c['file'].lower(), []).append(c)
    for c in claims:
        others = by_file.get((c['file'] or '').lower(), ())
        c['shared_with'] = sorted({o['login'] for o in others if o['login'].lower() != c['login'].lower()})
    for f in conn.execute('SELECT cf.claim_id, f.* FROM claim_functions cf JOIN functions f ON f.address = cf.address'
                          ' WHERE cf.ended_at IS NULL ORDER BY cf.address'):
        by_id[f['claim_id']]['functions'].append(f)
    return [c for c in claims if (login is None or c['login'].lower() == login.lower())
            and (ids is None or c['id'] in ids)]


# --- making, renewing and releasing ----------------------------------------------

def until(hours) -> str:
    return clock.iso(clock.now() + timedelta(hours=hours))


def _check_functions(conn, login, wanted) -> None:
    """Refuse functions that are not there, match already or are claimed. Names everything that is in the way."""
    conflicts, mine = [], []
    for address in wanted:
        holder = conn.execute('SELECT c.* FROM claim_functions cf JOIN claims c ON c.id = cf.claim_id'
                              ' WHERE cf.address = ? AND cf.ended_at IS NULL', (address,)).fetchone()
        if holder and holder['login'].lower() == login.lower():
            mine.append(holder['id'])
        elif holder:
            conflicts.append({'address': address, **_holder(holder)})
    if conflicts:
        who = ', '.join(sorted({c['login'] for c in conflicts}))
        raise ClaimError(f'Nothing was claimed: {who} is already working on part of this.', conflicts=conflicts)
    if mine:
        raise ClaimError(f'Nothing was claimed: part of this is already in your claim {mine[0]}.')


def _holder(c) -> dict:
    return {'login': c['login'], 'claim': c['id'], 'expires': c['expires_at'], 'pull': c['pull']}


def _resolve(conn, block) -> list[int]:
    """The functions of a block that still need work.

    Only functions asked for by address have to be there and not match yet: a range or a file has others too.
    """
    status = {}
    if block.get('range'):
        first, last = block['range']
        status = {r['address']: r['status'] for r in conn.execute(
            'SELECT address, status FROM functions WHERE address BETWEEN ? AND ?', (first, last))}
    for address in block.get('functions', ()):
        f = conn.execute('SELECT status FROM functions WHERE address = ?', (address,)).fetchone()
        if not block.get('file') and f is None:
            raise ClaimError(f'0x{address % 2**32:x} is not in the inventory.', 422)
        if not block.get('file') and f['status'] == 'matched':
            raise ClaimError(f'0x{address % 2**32:x} already matches, so there is nothing left to claim.')
        if f:
            status[address] = f['status']
    todo = sorted(a for a, s in status.items() if s != 'matched')
    if not todo and not block.get('file'):
        raise ClaimError('There is no function left to do in this range.')
    return todo


def _insert(conn, login, blocks, hours, branch) -> list[int]:
    """Claim blocks of (file, addresses), all or nothing. Inside a transaction, after _expire."""
    now = clock.iso(clock.now())
    addresses = [a for _, functions in blocks for a in functions]
    if len(set(addresses)) != len(addresses):
        raise ClaimError('The same function is in two of these blocks.', 422)
    files = [f.lower() for f, _ in blocks if f]
    if len(set(files)) != len(files):
        raise ClaimError('The same file is in two of these blocks.', 422)
    _check_functions(conn, login, addresses)
    for path in (f for f, _ in blocks if f):
        for c in conn.execute('SELECT * FROM claims WHERE file = ? AND released_at IS NULL', (path,)):
            if c['login'].lower() == login.lower():
                raise ClaimError(f'Nothing was claimed: {path} is already in your claim {c["id"]}.')
            if not is_header(path):
                raise ClaimError(f'Nothing was claimed: {c["login"]} is already working on {path}.',
                                 conflicts=[{'file': path, **_holder(c)}])
    have = conn.execute('SELECT COUNT(*) FROM claims WHERE login = ? AND released_at IS NULL', (login,)).fetchone()[0]
    if have + len(blocks) > MAX_BLOCKS:
        raise ClaimError(f'You can have {MAX_BLOCKS} claims at a time, and you have {have}. Release or finish one first.')
    held = conn.execute('SELECT COUNT(*) FROM claim_functions cf JOIN claims c ON c.id = cf.claim_id'
                        ' WHERE c.login = ? AND cf.ended_at IS NULL', (login,)).fetchone()[0]
    if held + len(addresses) > MAX_FUNCTIONS:
        raise ClaimError(f'You can have {MAX_FUNCTIONS} functions claimed at a time. You have {held}, and this is'
                         f' {len(addresses)} more.')
    ids = []
    for path, functions in blocks:
        ids.append(conn.execute(
            'INSERT INTO claims (login, file, shared, branch, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)',
            (login, path, bool(path and is_header(path)), branch, now, until(hours))).lastrowid)
        conn.executemany('INSERT INTO claim_functions (claim_id, address) VALUES (?, ?)',
                         [(ids[-1], a) for a in functions])
    return ids


def claim(conn, login, blocks, hours=HOURS, branch=None) -> list[int]:
    """Claim every block or none. A block is a dict with functions, range (first, last) and file."""
    try:
        with db.transaction(conn):
            _expire(conn)
            return _insert(conn, login, [(b.get('file'), _resolve(conn, b)) for b in blocks], hours, branch)
    except sqlite3.IntegrityError:  # the unique indexes are the last guard
        raise ClaimError('Nothing was claimed: someone claimed part of this a moment ago.') from None


def claim_free(conn, login, count, choices, hours=HOURS, branch=None) -> list[int]:
    """Claim up to COUNT unclaimed functions in one block, from the first of CHOICES (filters) that has any.

    Choosing and claiming is one step, so two people who ask at the same moment get different functions.
    """
    with db.transaction(conn):
        _expire(conn)
        for filters in choices:
            found = queries.free_functions(conn, count, **filters)
            if found:
                return _insert(conn, login, [(None, sorted(found))], hours, branch)
        raise ClaimError('No unclaimed function fits what you asked for.')


def _owned(conn, claim_id, login, is_admin=False):
    c = conn.execute('SELECT * FROM claims WHERE id = ? AND released_at IS NULL', (claim_id,)).fetchone()
    if c is None:
        raise ClaimError(f'Claim {claim_id} does not exist or has already ended.', 404)
    if c['login'].lower() != login.lower() and not is_admin:
        raise ClaimError(f'Claim {claim_id} is not yours: it belongs to {c["login"]}.', 403)
    return c


def _mine(conn, login, ids) -> list:
    """The person's claims with these ids, or all of them when ids is None."""
    if ids is None:
        return conn.execute('SELECT * FROM claims WHERE login = ? AND released_at IS NULL', (login,)).fetchall()
    return [_owned(conn, i, login) for i in dict.fromkeys(ids)]


def renew(conn, login, ids=None, hours=HOURS, branch=None) -> list[int]:
    """Give claims HOURS from now. Never makes one end sooner."""
    with db.transaction(conn):
        _expire(conn)
        mine = _mine(conn, login, ids)
        for c in mine:
            other = branch is not None and branch != c['branch']
            conn.execute('UPDATE claims SET expires_at = MAX(expires_at, ?), branch = ?, pull = ? WHERE id = ?',
                         (until(hours), branch if other else c['branch'], None if other else c['pull'], c['id']))
        return [c['id'] for c in mine]


def release(conn, login, ids=None) -> list[int]:
    with db.transaction(conn):
        _expire(conn)
        mine = [c['id'] for c in _mine(conn, login, ids)]
        _end(conn, mine, 'released')
        return mine


def release_as_admin(conn, claim_id, admin) -> str:
    """Returns whose claim it was."""
    with db.transaction(conn):
        _expire(conn)
        c = _owned(conn, claim_id, admin, is_admin=True)
        _end(conn, [claim_id], f'released by admin {admin}')
        return c['login']
