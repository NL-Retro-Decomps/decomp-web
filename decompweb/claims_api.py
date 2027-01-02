"""The claims API: what /api/claims accepts and answers. claims.py has the rules.

A function is written as "0x4773c0", or "spel:0x4773c0" in a game with several programs.
"""
from urllib.parse import parse_qs

from . import claims, scoring
from .game import PROGRAM_BITS

MAX_BODY = 64 * 1024


def _bad(message):
    return claims.ClaimError(message, 422)


def only(body, *known) -> dict:
    """The body, when it has no other fields: a misspelt one should not be ignored in silence."""
    if not isinstance(body, dict):
        raise _bad('The body has to be a JSON object.')
    unknown = sorted(set(body) - set(known))
    if unknown:
        raise _bad(f'Unknown: {", ".join(unknown)[:200]}. Known here: {", ".join(known)}.')
    return body


def integer(body, name, default, low, high):
    value = body.get(name)
    if value is None:
        return default
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise _bad(f'"{name}" has to be a whole number from {low} to {high}.')
    return value


def hours(body) -> int:
    return integer(body, 'hours', claims.HOURS, 1, claims.MAX_HOURS)


def branch(body) -> str | None:
    value = body.get('branch')
    if value is not None and (not isinstance(value, str) or not claims.BRANCH_RE.match(value)):
        raise _bad('"branch" has to be the name of a git branch.')
    return value


def ids(body) -> list[int] | None:
    value = body.get('ids')
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > 100 \
            or any(not isinstance(i, int) or isinstance(i, bool) or not 0 < i < 2**63 for i in value):
        raise _bad('"ids" has to be a list of claim numbers.')
    return value


def _function(game, text) -> int:
    try:
        return game.key_of(text)
    except (KeyError, ValueError, AttributeError):
        programs = ' or '.join(f'"{p.id}:0x401000"' for p in game.programs)
        raise _bad(f'{str(text)[:60]!r} is not a function. Write it as {programs or chr(34) + "0x401000" + chr(34)}.') from None


def block(game, raw) -> dict:
    only(raw, 'functions', 'range', 'file')
    out = {}
    if raw.get('file') is not None:
        path = raw['file']
        if not isinstance(path, str) or len(path) > 200 or not claims.FILE_RE.match(path):
            raise _bad('"file" has to be a path in the repository, such as "src/game/car.cpp".')
        out['file'] = path
    if raw.get('functions') is not None:
        if not isinstance(raw['functions'], list) or not raw['functions'] and not out.get('file'):
            raise _bad('"functions" has to be a list with at least one function.')
        out['functions'] = list(dict.fromkeys(_function(game, f) for f in raw['functions']))
    if raw.get('range') is not None:
        ends = raw['range']
        if not isinstance(ends, list) or len(ends) != 2:
            raise _bad('"range" has to be the first and the last function.')
        first, last = (_function(game, f) for f in ends)
        if first > last or first >> PROGRAM_BITS != last >> PROGRAM_BITS:
            raise _bad('"range" has to run from a lower to a higher address in one program.')
        out['range'] = (first, last)
    if len([k for k in ('range', 'functions') if k in out]) == 2 or 'range' in out and 'file' in out:
        raise _bad('A block is a list of functions, a range, or a file (with the functions in it).')
    if not out:
        raise _bad('A block needs "functions", "range" or "file".')
    return out


def blocks(game, body) -> list[dict]:
    value = body.get('blocks')
    if not isinstance(value, list) or not 1 <= len(value) <= claims.MAX_BLOCKS:
        raise _bad(f'"blocks" has to be a list of 1 to {claims.MAX_BLOCKS} blocks.')
    return [block(game, b) for b in value]


def choices(game, body) -> list[dict]:
    """Filters for "give me something free": what was asked, or else the site's good first functions, then any."""
    asked = {k: body[k] for k in ('q', 'status', 'program', 'min', 'max') if body.get(k) is not None}
    for k in ('q', 'status', 'program'):
        if not isinstance(asked.get(k, ''), str):
            raise _bad(f'"{k}" has to be text.')
    if asked.get('status') and asked['status'] not in (*scoring.STATUSES, 'open') or asked.get('status') == 'matched':
        raise _bad(f'"status" has to be one of: open, {", ".join(s for s in scoring.STATUSES if s != "matched")}.')
    if 'program' in asked and game.program_index(asked['program']) is None:
        raise _bad('This game has no such program.')
    starter = {k: int(v[0]) if k in ('min', 'max') else v[0] for k, v in parse_qs(game.starter_query).items()}

    def filters(f):
        return {'q': f.get('q', '')[:100], 'status': f.get('status') or 'open',
                'program': game.program_index(f.get('program')),
                'min_size': integer(f, 'min', None, 1, 10**9), 'max_size': integer(f, 'max', None, 1, 10**9)}
    return [filters(asked)] if asked else [filters(starter), filters({})]


def shown(game, c) -> dict:
    """An open claim as the API gives it."""
    return {'id': c['id'], 'login': c['login'], 'file': c['file'],
            'functions': [game.ref(f['address']) for f in c['functions']],
            'shared_with': c['shared_with'], 'pull': c['pull'],
            'created': c['created_at'], 'expires': c['expires_at']}


def refused(game, e) -> dict:
    conflicts = [{**({'function': game.ref(c['address'])} if 'address' in c else {}),
                  **{k: v for k, v in c.items() if k != 'address'}} for c in e.conflicts]
    return {'error': str(e), **({'conflicts': conflicts} if conflicts else {})}


def limits() -> dict:
    return {'claims': claims.MAX_BLOCKS, 'functions': claims.MAX_FUNCTIONS,
            'hours': claims.HOURS, 'max_hours': claims.MAX_HOURS}
