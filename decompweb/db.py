"""SQLite storage: schema, connections, snapshots for backups and restoring them."""
import logging
import os
import re
import sqlite3
import time
from pathlib import Path

from . import clock, scoring

log = logging.getLogger(__name__)

RESTORE_MARKER = '.restored'

CLAIMS_SCHEMA = """
-- One row per claim: a block of functions, a source file, or a file with functions (claims.py).
CREATE TABLE IF NOT EXISTS claims (
    id             INTEGER PRIMARY KEY,
    login          TEXT NOT NULL COLLATE NOCASE,
    file           TEXT COLLATE NOCASE,
    shared         INTEGER NOT NULL DEFAULT 0,  -- 1 for a header, which can have several claims
    branch         TEXT,
    pull           INTEGER,                     -- the open pull request from that branch
    created_at     TEXT NOT NULL,
    expires_at     TEXT NOT NULL,
    released_at    TEXT,
    release_reason TEXT
);
CREATE INDEX IF NOT EXISTS claims_open ON claims(login) WHERE released_at IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS claims_one_per_file ON claims(file) WHERE released_at IS NULL AND shared = 0;

CREATE TABLE IF NOT EXISTS claim_functions (
    claim_id INTEGER NOT NULL REFERENCES claims(id),
    address  INTEGER NOT NULL,
    ended_at TEXT,
    PRIMARY KEY (claim_id, address)
);
-- At most one open claim per function.
CREATE UNIQUE INDEX IF NOT EXISTS claim_functions_one_open ON claim_functions(address) WHERE ended_at IS NULL;
"""

SCHEMA = CLAIMS_SCHEMA + """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- One row per CI report received from a build of main.
CREATE TABLE IF NOT EXISTS ingests (
    id                  INTEGER PRIMARY KEY,
    commit_sha          TEXT NOT NULL UNIQUE,
    received_at         TEXT NOT NULL,
    generated_at        TEXT,
    pr_number           INTEGER,
    pr_title            TEXT,
    pr_author           TEXT COLLATE NOCASE,
    game_functions      INTEGER NOT NULL,
    game_bytes          INTEGER NOT NULL,
    matched_functions   INTEGER NOT NULL,
    matched_bytes       INTEGER NOT NULL,
    effective_functions INTEGER NOT NULL,
    effective_bytes     INTEGER NOT NULL
);

-- The people credited for an ingest: the PR author and co-authors, bots and AI assistants left out.
CREATE TABLE IF NOT EXISTS ingest_contributors (
    ingest_id INTEGER NOT NULL REFERENCES ingests(id),
    login     TEXT NOT NULL COLLATE NOCASE,
    PRIMARY KEY (ingest_id, login)
);

-- Current state of every game function. address also holds the program (game.py).
-- best_status is the highest status it
-- ever reached, so points are only awarded the first time.
CREATE TABLE IF NOT EXISTS functions (
    address        INTEGER PRIMARY KEY,
    size           INTEGER NOT NULL,
    name           TEXT,
    hint           TEXT,
    status         TEXT NOT NULL,
    matching       REAL,
    best_status    TEXT NOT NULL,
    changed_ingest INTEGER REFERENCES ingests(id)
);
CREATE INDEX IF NOT EXISTS functions_status ON functions(status, size);

-- Status changes per ingest: the history behind the activity list and the scores.
CREATE TABLE IF NOT EXISTS changes (
    ingest_id  INTEGER NOT NULL REFERENCES ingests(id),
    address    INTEGER NOT NULL,
    old_status TEXT NOT NULL,
    new_status TEXT NOT NULL,
    matching   REAL,
    PRIMARY KEY (ingest_id, address)
);
CREATE INDEX IF NOT EXISTS changes_address ON changes(address);

CREATE TABLE IF NOT EXISTS awards (
    id        INTEGER PRIMARY KEY,
    ingest_id INTEGER NOT NULL REFERENCES ingests(id),
    address   INTEGER NOT NULL,
    login     TEXT NOT NULL COLLATE NOCASE,
    kind      TEXT NOT NULL CHECK (kind IN ('matched', 'effective')),
    points    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS awards_login ON awards(login);
CREATE INDEX IF NOT EXISTS awards_address ON awards(address);

CREATE TABLE IF NOT EXISTS users (
    login         TEXT PRIMARY KEY COLLATE NOCASE,
    github_id     INTEGER NOT NULL UNIQUE,
    avatar_url    TEXT,
    created_at    TEXT NOT NULL,
    last_login_at TEXT NOT NULL
);

-- Tokens for the claims API (tokens.py). Only the SHA-256 hash is kept.
CREATE TABLE IF NOT EXISTS tokens (
    id           INTEGER PRIMARY KEY,
    github_id    INTEGER NOT NULL,
    name         TEXT NOT NULL,
    hash         TEXT NOT NULL UNIQUE,
    created_at   TEXT NOT NULL,
    last_used_at TEXT,
    revoked_at   TEXT
);

-- Contributors an admin left off the scoreboard. Their points stay recorded.
CREATE TABLE IF NOT EXISTS hidden_logins (
    login     TEXT PRIMARY KEY COLLATE NOCASE,
    hidden_at TEXT NOT NULL,
    hidden_by TEXT NOT NULL
);
"""


def connect(path) -> sqlite3.Connection:
    # One request uses its connection from several of the server's worker threads, one after the other, never at the
    # same time; sqlite3's own check would refuse that.
    conn = sqlite3.connect(str(path), timeout=10, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys = ON')
    conn.execute('PRAGMA busy_timeout = 10000')
    return conn


class transaction:
    """BEGIN IMMEDIATE ... COMMIT, rolled back on an exception."""

    def __init__(self, conn):
        self.conn = conn

    def __enter__(self):
        self.conn.execute('BEGIN IMMEDIATE')
        return self.conn

    def __exit__(self, exc_type, exc, tb):
        self.conn.execute('ROLLBACK' if exc_type else 'COMMIT')
        return False


def init(settings) -> None:
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    restore_if_marked(settings)
    conn = connect(settings.db_path)
    try:
        conn.execute('PRAGMA journal_mode = WAL')
        prepare(conn)
        remove_ai_credit(conn)
    finally:
        conn.close()


def prepare(conn) -> None:
    """Create what is missing, in a new database, an older one or a restored backup."""
    move_old_claims(conn)
    conn.executescript(SCHEMA)


def move_old_claims(conn) -> None:
    """Before 2027 a claim was one function. A person's open ones become one claim, which ends when the last would."""
    if not any(c['name'] == 'address' for c in conn.execute('PRAGMA table_info(claims)')):
        return
    now = clock.iso(clock.now())
    with transaction(conn):
        conn.execute('ALTER TABLE claims RENAME TO claims_before')
        conn.execute("UPDATE claims_before SET released_at = expires_at, release_reason = 'expired'"
                     ' WHERE released_at IS NULL AND expires_at <= ?', (now,))
        for statement in re.sub(r'--.*', '', CLAIMS_SCHEMA).split(';'):
            conn.execute(statement)
        conn.execute('INSERT INTO claims (id, login, created_at, expires_at, released_at, release_reason)'
                     ' SELECT id, login, created_at, expires_at, released_at, release_reason FROM claims_before'
                     ' WHERE released_at IS NOT NULL')
        conn.execute('INSERT INTO claims (id, login, created_at, expires_at)'
                     ' SELECT MIN(id), login, MIN(created_at), MAX(expires_at) FROM claims_before'
                     ' WHERE released_at IS NULL GROUP BY login')
        conn.execute('INSERT INTO claim_functions (claim_id, address, ended_at)'
                     ' SELECT id, address, released_at FROM claims_before WHERE released_at IS NOT NULL')
        conn.execute('INSERT INTO claim_functions (claim_id, address) SELECT c.id, b.address FROM claims_before b'
                     ' JOIN claims c ON c.login = b.login AND c.released_at IS NULL WHERE b.released_at IS NULL')
        moved = conn.execute('SELECT COUNT(*) FROM claims_before WHERE released_at IS NULL').fetchone()[0]
        conn.execute('DROP TABLE claims_before')
    log.warning('Moved the claims to the new tables; %d functions are still claimed', moved)


def remove_ai_credit(conn) -> int:
    """Give points that went to AI assistants to the people they were split with. Returns the awards removed.

    Runs at every start, so it also repairs a restored backup and points given
    before a login was added to scoring.AI_LOGINS.
    """
    logins = sorted(scoring.AI_LOGINS)
    is_ai = f"login IN ({','.join('?' * len(logins))})"
    with transaction(conn):
        rows = conn.execute(f'SELECT ingest_id, address, kind, SUM(points) AS points, COUNT(*) AS n FROM awards'
                            f' WHERE {is_ai} GROUP BY ingest_id, address, kind', logins).fetchall()
        conn.execute(f'DELETE FROM awards WHERE {is_ai}', logins)
        conn.execute(f'DELETE FROM ingest_contributors WHERE {is_ai}', logins)
        for r in rows:
            people = [p['id'] for p in conn.execute(
                'SELECT id FROM awards WHERE ingest_id = ? AND address = ? AND kind = ?',
                (r['ingest_id'], r['address'], r['kind']))]
            conn.executemany('UPDATE awards SET points = points + ? WHERE id = ?',
                             [(r['points'] / len(people), p) for p in people])
    removed = sum(r['n'] for r in rows)
    if removed:
        log.warning('Removed %d awards of AI assistants; their points went to the co-authors', removed)
    return removed


def get_meta(conn, key, default=None):
    row = conn.execute('SELECT value FROM meta WHERE key = ?', (key,)).fetchone()
    return row['value'] if row else default


def set_meta(conn, key, value) -> None:
    conn.execute('INSERT INTO meta(key, value) VALUES (?, ?) '
                 'ON CONFLICT(key) DO UPDATE SET value = excluded.value', (key, value))


def snapshot(settings) -> Path:
    """Write a consistent copy of the database to the backup directory.

    The backup job runs this before it archives the backup directory.
    """
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    target = settings.backup_dir / settings.game.database_file
    tmp = target.with_suffix('.tmp')
    src = connect(settings.db_path)
    dst = sqlite3.connect(str(tmp))
    try:
        src.backup(dst)
        # A copy in WAL mode cannot be read without creating -wal and -shm files
        # next to it, which the site may not do in the root-owned backup directory.
        dst.execute('PRAGMA journal_mode = DELETE')
    finally:
        dst.close()
        src.close()
    os.replace(tmp, target)
    return target


def restore_if_marked(settings) -> bool:
    """Replace the database with the backup snapshot after a restore.

    The restore script writes a timestamp to <backup_dir>/.restored. Each new
    timestamp is applied once: the database remembers the last one it was
    restored from.
    """
    marker = settings.backup_dir / RESTORE_MARKER
    snap = settings.backup_dir / settings.game.database_file
    if not (marker.is_file() and snap.is_file()):
        return False
    stamp = marker.read_text().strip() or str(marker.stat().st_mtime)
    db = settings.db_path
    if db.exists():
        conn = connect(db)
        try:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'meta'").fetchone() \
                    and get_meta(conn, 'restored_from') == stamp:
                return False
        finally:
            conn.close()

    tmp = db.with_suffix('.restoring')
    # immutable: read the file as it is, without the -shm file a WAL-mode copy
    # would need. Older backups hold such copies, and the site cannot write
    # to the backup directory.
    src = sqlite3.connect(f'file:{snap}?mode=ro&immutable=1', uri=True)
    dst = sqlite3.connect(str(tmp))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    for suffix in ('', '-wal', '-shm'):
        Path(f'{db}{suffix}').unlink(missing_ok=True)
    os.replace(tmp, db)
    conn = connect(db)
    try:
        prepare(conn)
        set_meta(conn, 'restored_from', stamp)
        set_meta(conn, 'restored_at', time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()))
    finally:
        conn.close()
    log.warning('Restored the database from %s (restore %s)', snap, stamp)
    return True
