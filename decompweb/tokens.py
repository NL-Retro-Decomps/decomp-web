"""Tokens for the claims API. A person makes one on the website; it can only manage that person's claims.

Only a hash is stored. Tokens belong to the GitHub account's id, so they follow a rename, and whoever takes
the old login later doesn't get them.
"""
import hashlib
import secrets

from . import clock, db

PREFIX = 'dwc_'
MAX_TOKENS = 10


class TokenError(Exception):
    pass


def _hash(token: str) -> str:
    # The token is 256 random bits, so a plain hash can't be guessed back.
    return hashlib.sha256(token.encode()).hexdigest()


def create(conn, login, name) -> str:
    """Returns the token. This is the only time anyone can see it."""
    name = ' '.join(name.split())[:60] or 'unnamed'
    token = PREFIX + secrets.token_urlsafe(32)
    with db.transaction(conn):
        user = conn.execute('SELECT github_id FROM users WHERE login = ?', (login,)).fetchone()
        if user is None:
            raise TokenError('Sign out and in again first.')
        if len(live(conn, login)) >= MAX_TOKENS:
            raise TokenError(f'You already have {MAX_TOKENS} tokens. Withdraw one first.')
        conn.execute('INSERT INTO tokens (github_id, name, hash, created_at) VALUES (?, ?, ?, ?)',
                     (user['github_id'], name, _hash(token), clock.iso(clock.now())))
    return token


def live(conn, login) -> list:
    return conn.execute('SELECT t.id, t.name, t.created_at, t.last_used_at FROM tokens t'
                        ' JOIN users u ON u.github_id = t.github_id'
                        ' WHERE u.login = ? AND t.revoked_at IS NULL ORDER BY t.id DESC', (login,)).fetchall()


def revoke(conn, login, token_id) -> bool:
    return conn.execute('UPDATE tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL'
                        ' AND github_id = (SELECT github_id FROM users WHERE login = ?)',
                        (clock.iso(clock.now()), token_id, login)).rowcount == 1


def login_of(conn, token) -> str | None:
    """Whose token this is, or None when it is unknown or withdrawn."""
    row = conn.execute('SELECT t.id, u.login FROM tokens t JOIN users u ON u.github_id = t.github_id'
                       ' WHERE t.hash = ? AND t.revoked_at IS NULL', (_hash(token),)).fetchone()
    if row is None:
        return None
    conn.execute('UPDATE tokens SET last_used_at = ? WHERE id = ?', (clock.iso(clock.now()), row['id']))
    return row['login']
