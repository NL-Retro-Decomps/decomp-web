"""Which claims have an open pull request, so they stay while it is open.

A claim can name the branch the work is on. Every few minutes the site asks GitHub for the repository's open
pull requests, and a claim belongs to the one from the same person and the same branch. GitHub doesn't have to
call the site for this, and nobody has to link anything by hand.
"""
import logging

import httpx

from . import claims, clock, db

log = logging.getLogger(__name__)
CHECK_SECONDS = 300
MAX_PAGES = 10


def fetch_open(settings, transport=None) -> dict:
    """{(login in lower case, branch): number} of every open pull request."""
    # The OAuth App's own id and secret only raise GitHub's hourly limit; they give no access to anything.
    auth = (settings.github_client_id, settings.github_client_secret) if settings.login_enabled else None
    found = {}
    with httpx.Client(transport=transport, timeout=15, auth=auth) as http:
        for page in range(1, MAX_PAGES + 1):
            r = http.get(f'https://api.github.com/repos/{settings.repo}/pulls',
                         params={'state': 'open', 'per_page': 100, 'page': page, 'sort': 'created', 'direction': 'asc'},
                         headers={'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28'})
            r.raise_for_status()
            pulls = r.json()
            for p in pulls:
                if p.get('user'):
                    found[p['user']['login'].lower(), p['head']['ref']] = p['number']
            if len(pulls) < 100:
                return found
    raise RuntimeError(f'more than {MAX_PAGES * 100} open pull requests')


def check(settings, transport=None) -> None:
    """Renew the claims whose pull request is open. When GitHub doesn't answer, nothing changes."""
    conn = db.connect(settings.db_path)
    try:
        if not conn.execute('SELECT 1 FROM claims WHERE released_at IS NULL AND branch IS NOT NULL').fetchone():
            return
        found = fetch_open(settings, transport)
        with db.transaction(conn):
            for c in conn.execute('SELECT * FROM claims WHERE released_at IS NULL AND branch IS NOT NULL').fetchall():
                number = found.get((c['login'].lower(), c['branch']))
                # Renewed each time, so a claim has a full day left when its pull request closes.
                until = claims.until(claims.HOURS) if number else c['expires_at']
                conn.execute('UPDATE claims SET pull = ?, expires_at = MAX(expires_at, ?) WHERE id = ?',
                             (number, until, c['id']))
            db.set_meta(conn, 'pulls_checked_at', clock.iso(clock.now()))
    finally:
        conn.close()


def check_or_log(settings, transport=None) -> None:
    try:
        check(settings, transport)
    except Exception as e:  # the next round tries again
        log.warning('could not check the open pull requests: %s', e)
