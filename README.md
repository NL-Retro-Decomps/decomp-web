# decomp-web

The websites of the NL-Retro-Decomps projects: progress, the function list with claims, and the scoreboard. One app, with a folder for each game. FastAPI with SQLite, server-rendered pages, and small scripts: the chart tooltip, the number keys of the menu, the milestones, the map of all functions on the functions page (its data comes from `/api/map`), and the Play page around a game that has a browser version. It started as the `web/` folder of [grachtenracer](https://github.com/NL-Retro-Decomps/grachtenracer), and that history is kept here.

## A game's folder

`DECOMPWEB_GAME` names a folder in `games/`:

| File | Holds |
|---|---|
| `game.toml` | Name, texts, repository, good first functions, and the programs when there is more than one |
| `templates/` | `scene.html` (the drawing in the title band), `cover.html`, `vehicle.html` (what moves along the track), `enter.html` (the steps to join), `how.html`, `manual.html`, and `play.html` for a game with a Play page. A template here replaces the shared one with the same name. |
| `static/` | Cover, and two stylesheets after the site's own if `game.toml` names them: `<name>.css` and, for dark mode, `<name>-dark.css`. A file here replaces the shared one with the same name. |

With `programs` in `game.toml`, every function in `progress.json` names its program, and its page is at `/functions/<program>/<address>`. Functions are stored by the place of their program in that list, so never reorder the programs of a live site; add new ones at the end.

## Run it locally

```sh
uv venv && uv pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m pytest -q tests
.venv/bin/python -m decompweb sim --game grachtenracer --port 8001
```

The simulator shows the real pages on a made-up database, with a panel to reach each checkpoint, and reloads when a template, style or script changes. `http://127.0.0.1:8001/#celebrate` replays the latest checkpoint. For an empty site as it runs on the server:

```sh
DECOMPWEB_GAME=grachtenracer DECOMPWEB_DATA=/tmp/decompweb DECOMPWEB_SECRET_KEY=dev DECOMPWEB_INGEST_TOKEN=dev \
  .venv/bin/python -m decompweb serve --port 8000
```

A game's own repository has `tools/publish_progress.py`, which fills the site from a build's `progress.json`. For the Play page, build the browser version in the game's repository and set `DECOMPWEB_PLAY` to its folder.

Sign-in needs a GitHub OAuth App whose callback URL is `<base url>/auth/github/callback`. Without one, everything except making tokens for claims works.

## Settings

| Variable | Meaning |
|---|---|
| `DECOMPWEB_GAME` | The folder in `games/`. Required. |
| `DECOMPWEB_DATA` | Data directory (default `/data`). The database is `db/<database>.sqlite3`, the backup snapshot `backup/<database>.sqlite3`, with `database` from `game.toml`. |
| `DECOMPWEB_SECRET_KEY` | Signs session cookies. Without it, sign-ins end when the site restarts. |
| `DECOMPWEB_INGEST_TOKEN` | Bearer token CI sends to `/api/ingest`. Empty turns the endpoint off. |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | The OAuth App for sign-in. Empty turns sign-in off. |
| `DECOMPWEB_BASE_URL` | Public address, e.g. `https://grachtenracer.retrodecomps.nl`. Cookies are marked secure when it starts with https. |
| `DECOMPWEB_ADMINS` | Comma-separated GitHub logins that may open `/admin`. |
| `DECOMPWEB_REPO` | `owner/name` for links (default: `repo` in `game.toml`). |
| `DECOMPWEB_PLAY` | Folder with the browser version of the game. Without it there is no Play page. The full image sets it. |
| `DECOMPWEB_ENV` | `staging` shows a banner. |

## How progress arrives

Every build of `main` runs `tools/publish_progress.py`, which sends the commit, its pull request, the people to credit and `progress.json` to `/api/ingest`. The site compares each function with the previous build and awards points for first matches (see the scoreboard page for the rules). A commit it has seen before is ignored, so a re-run does no harm.

## Claims

A claim says who works on what. It never blocks a pull request. People and their assistants claim through `/api/claims` with a token from `/tokens`; the website shows the claims, and admins can release one. The page `/claims` has the rules, the calls and an example.

- **Code:** `claims.py` has the rules, `claims_api.py` reads and writes the JSON, `tokens.py` keeps the tokens (only a SHA-256 hash, under the GitHub account's id), `pulls.py` the link with pull requests.
- **Errors:** every refusal is JSON with `error`. 401: no working token. 403: someone else's claim. 404: no such open claim. 409: taken, or over a limit, with `conflicts` when others have part of it. 422: the request is wrong.
- **Files:** the site doesn't know which functions are in a file, so whoever claims a file sends its functions along. Functions that match already or aren't in the inventory are left out.
- **Pull requests:** every 5 minutes, when an open claim names a branch, the site asks GitHub for the open pull requests. A claim belongs to the one by the same person from the same branch, and is renewed while that is open. When GitHub doesn't answer, such claims wait instead of ending.
- **Older databases:** until 2027 a claim was one function. On the first start the site moves those claims: a person's open ones become one claim. An older version of the site can't read the new tables, so going back needs a backup from before.

## Backups

`python -m decompweb snapshot` writes a consistent copy of the database to the `backup` folder; the server's backup job runs it before each backup and saves only that folder. After a restore, the restore script writes a timestamp to `backup/.restored`. On its next start the site replaces its database with the snapshot once and remembers that timestamp, so later restarts keep newer data.

## Tests

`docker build --target test .` runs them in the image. The shared tests run on Grachten Racer's folder; `tests/test_games.py` opens every page of every game.

## Moving a site from grachtenracer's `web/`

The settings were called `GRACHTENWEB_*` there and the module `grachtenweb`; the database file and the session cookie keep their names, so an existing database and sign-ins carry over.
