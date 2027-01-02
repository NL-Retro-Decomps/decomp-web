"""python -m decompweb sim: the website with made-up progress behind it, for working on the milestone celebrations.

usage: python -m decompweb sim --game GAME [--host 127.0.0.1] [--port 8001] [--data DIR]

Serves the real app (templates, styles and scripts as they are) on a throwaway database: a made-up game of 1,500
functions and a history of builds by made-up contributors, about 34% matched. Nothing of the real site's data is
read. "Sign in" signs in as a made-up admin, without GitHub. The home page gets a dev panel (static/milestones.js): one button per checkpoint, which adds made-up builds
until the matched share reaches it, and buttons to replay, to forget what the browser has seen and to start over.

For live work: templates, styles and scripts are read again on every request, and the page asks /sim/version every
second and reloads when one of them changed; a change to a .py file restarts the server (uvicorn's reload)."""
import os
import random
import secrets
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import Request
from fastapi.responses import RedirectResponse

from . import clock, config, db
from .game import GAMES, load

HERE = Path(__file__).resolve().parent
# made-up logins, none of them a real contributor's
PEOPLE = ['canal-coder', 'bridgekeeper', 'waterfiets', 'stroopwafel99', 'de-pont', 'sluiswachter', 'gracht-gnome',
          'speedboot', 'kade-kat']
FUNCTIONS = 1500
START = 34                       # the made-up history ends here, in matched %


def settings_for(data: Path):
    return config.from_env({'DECOMPWEB_DATA': str(data), 'DECOMPWEB_SECRET_KEY': os.environ.get('DECOMPWEB_SIM_SECRET') or secrets.token_hex(32),
                            'DECOMPWEB_GAME': os.environ.get('DECOMPWEB_GAME', ''),
                            'DECOMPWEB_ENV': 'sim', 'DECOMPWEB_ADMINS': PEOPLE[0],
                            'GITHUB_CLIENT_ID': 'sim', 'GITHUB_CLIENT_SECRET': 'sim',
                            'DECOMPWEB_PLAY': os.environ.get('DECOMPWEB_PLAY', '')})


def add_functions(conn) -> None:
    """The made-up game's functions, all still to do; the same sizes every time."""
    rng = random.Random(2000)
    address = 0x401000
    for n in range(FUNCTIONS):
        size = int(rng.lognormvariate(4.6, .9)) + 8
        conn.execute("INSERT INTO functions (address, size, name, hint, status, best_status)"
                     " VALUES (?, ?, ?, '', 'todo', 'todo')", (address, size, f'FUN_{address:08x}'))
        address += size + (16 - size % 16) % 16


def seed(conn) -> None:
    """The made-up game, with builds over the past 120 days up to START% matched."""
    add_functions(conn)
    reach(conn, START, days_back=120)
    add_claims(conn)


def add_claims(conn) -> None:
    """A claim of each kind: a few functions, a file with many, one with a pull request and a shared header."""
    todo = [r[0] for r in conn.execute("SELECT address FROM functions WHERE status = 'todo' ORDER BY address LIMIT 18")]
    now = datetime.now(timezone.utc)
    for login, file, pull, functions in ((PEOPLE[1], None, None, todo[:2]), (PEOPLE[2], 'src/boat.cpp', None, todo[2:14]),
                                         (PEOPLE[3], None, 874, todo[14:]), (PEOPLE[3], 'src/boat.h', None, []),
                                         (PEOPLE[2], 'src/boat.h', None, [])):
        row = conn.execute('INSERT INTO claims (login, file, shared, pull, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?)',
                           (login, file, file == 'src/boat.h', pull, clock.iso(now), clock.iso(now + timedelta(hours=24)))).lastrowid
        conn.executemany('INSERT INTO claim_functions (claim_id, address) VALUES (?, ?)', [(row, a) for a in functions])


def game_bytes(conn) -> int:
    return conn.execute('SELECT SUM(size) FROM functions').fetchone()[0]


def reach(conn, at: int, days_back: float = 0) -> None:
    """Add builds, three per checkpoint stretch, each matching some functions for made-up people, until the
    matched bytes reach AT% of the game. With DAYS_BACK the builds are spread over that many past days."""
    total = game_bytes(conn)
    goal = -(-total * at // 100)
    matched = conn.execute("SELECT COALESCE(SUM(size), 0) FROM functions WHERE status = 'matched'").fetchone()[0]
    if matched >= goal:
        return
    rng = random.Random()
    todo = [dict(r) for r in conn.execute("SELECT address, size, status FROM functions WHERE status != 'matched'"
                                          " ORDER BY random()")]
    builds = max(1, (goal - matched) * 30 // total)
    per_build = -(-(goal - matched) // builds)
    now = datetime.now(timezone.utc)
    for b in range(builds):
        when = now - timedelta(days=days_back * (builds - b - 1) / builds) if days_back else now
        target = min(goal, matched + per_build)
        people = rng.sample(PEOPLE, rng.randint(1, 3))
        row = conn.execute('SELECT COALESCE(MAX(id), 0) + 1 FROM ingests').fetchone()[0]
        done = []
        while matched < target and todo:
            f = todo.pop()
            matched += f['size']
            done.append(f)
        conn.execute('INSERT INTO ingests (id, commit_sha, received_at, pr_number, pr_title, pr_author,'
                     ' game_functions, game_bytes, matched_functions, matched_bytes, effective_functions,'
                     ' effective_bytes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, 0, 0)',
                     (row, f'{rng.getrandbits(160):040x}', when.strftime('%Y-%m-%dT%H:%M:%SZ'), 800 + row,
                      'Made-up build', people[0], FUNCTIONS, total, matched))
        conn.execute('UPDATE ingests SET matched_functions = (SELECT COUNT(*) FROM functions'
                     " WHERE status = 'matched') + ? WHERE id = ?", (len(done), row))
        for login in people:
            conn.execute('INSERT INTO ingest_contributors (ingest_id, login) VALUES (?, ?)', (row, login))
        for f in done:
            conn.execute("UPDATE functions SET status = 'matched', best_status = 'matched', matching = 1,"
                         ' changed_ingest = ? WHERE address = ?', (row, f['address']))
            conn.execute("INSERT INTO changes (ingest_id, address, old_status, new_status, matching)"
                         " VALUES (?, ?, ?, 'matched', 1)", (row, f['address'], f['status']))
            conn.execute("INSERT INTO awards (ingest_id, address, login, kind, points) VALUES (?, ?, ?, 'matched', ?)",
                         (row, f['address'], rng.choice(people), f['size']))
        if matched >= goal:
            break


def reset(conn) -> None:
    """Back to 0%: no builds, every function to do."""
    for table in ('claim_functions', 'claims', 'awards', 'changes', 'ingest_contributors', 'functions', 'ingests'):
        conn.execute(f'DELETE FROM {table}')
    add_functions(conn)


def version() -> str:
    """The newest change of a template, style or script."""
    newest = max(p.stat().st_mtime_ns for d in (HERE / 'templates', HERE / 'static', GAMES) for p in d.rglob('*') if p.is_file())
    return str(newest)


def make_app():
    """The app for uvicorn's factory: the real one on the sim database, plus the /sim routes."""
    from .app import create_app
    settings = settings_for(Path(os.environ['DECOMPWEB_SIM_DATA']))
    db.init(settings)
    conn = db.connect(settings.db_path)
    with db.transaction(conn):
        if not conn.execute('SELECT 1 FROM functions LIMIT 1').fetchone():
            seed(conn)
    conn.close()
    app = create_app(settings)

    def run(fn, *a):
        c = db.connect(settings.db_path)
        try:
            with db.transaction(c):
                fn(c, *a)
        finally:
            c.close()

    @app.get('/sim/reach')
    def sim_reach(at: int):
        run(reach, max(1, min(100, at)))
        return {'ok': True}

    @app.get('/sim/reset')
    def sim_reset():
        run(reset)
        return {'ok': True}

    # In front of the real one: signs in as a made-up person (an admin too), without GitHub.
    @app.get('/login')
    def sim_login(request: Request):
        request.session['login'] = PEOPLE[0]
        run(lambda c: c.execute('INSERT OR IGNORE INTO users VALUES (?, 1, NULL, ?, ?)',
                                (PEOPLE[0], clock.iso(clock.now()), clock.iso(clock.now()))))
        return RedirectResponse('/', status_code=303)
    app.router.routes.insert(0, app.router.routes.pop())

    @app.get('/sim/version')
    def sim_version():
        return {'version': version()}

    return app


def main(host: str, port: int, data: str | None, game: str | None = None) -> None:
    import uvicorn
    if game:
        os.environ['DECOMPWEB_GAME'] = game
    load(os.environ.get('DECOMPWEB_GAME', ''))  # say now which games there are, not in the server's process
    os.environ['DECOMPWEB_SIM_SECRET'] = secrets.token_hex(32)
    os.environ['DECOMPWEB_SIM_DATA'] = data or tempfile.mkdtemp(prefix='decompweb-sim-')
    print(f'simulator on http://{host}:{port}/ (data in {os.environ["DECOMPWEB_SIM_DATA"]})')
    uvicorn.run('decompweb.sim:make_app', factory=True, host=host, port=port, reload=True,
                reload_dirs=[str(HERE)], access_log=False)
