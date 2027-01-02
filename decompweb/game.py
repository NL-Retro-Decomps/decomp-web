"""The game a site is about: games/<id>/game.toml, with its own templates/ and static/ next to it.

A program's functions are stored by address. Two programs of one game can use the same addresses, so
the number of the program, its place in game.toml, is kept above the 32 bits of the address. That
number is 0 for a game with one program. Never change the order of the programs of a live site.
"""
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from markupsafe import Markup

GAMES = Path(__file__).resolve().parent.parent / 'games'
PROGRAM_BITS = 32


@dataclass(frozen=True)
class Program:
    id: str    # in addresses of pages and in progress.json
    file: str  # as people know it


@dataclass(frozen=True)
class Game:
    id: str
    folder: Path
    name: str
    description: str     # for search engines
    tagline: str         # under the title
    about: str           # in the footer
    not_counted: str     # what is left out of the progress
    repo: str            # owner/name on GitHub
    database: str        # name of the database file and the session cookie
    search_example: str
    starter_query: str   # the filters of /functions that show good first functions
    track_start: str     # the names at both ends of the home page's track
    track_end: str
    map_title: str       # above the map on /functions
    map_order: str
    stops: tuple = ()    # places along the track: {at: percent, name}
    stylesheet: str = ''  # <name>.css and <name>-dark.css in static/, after site.css
    play_files: tuple = ()  # the browser version's files, when the game has one
    programs: tuple = ()    # only for a game with more than one

    @property
    def database_file(self) -> str:
        return f'{self.database}.sqlite3'

    @property
    def session_cookie(self) -> str:
        return f'{self.database}_session'

    def program_index(self, program) -> int | None:
        return next((i for i, p in enumerate(self.programs) if p.id == program), None)

    def key(self, program, address: int) -> int:
        """The number a function is stored under. KeyError when the program is not one of the game's."""
        if not self.programs:
            if program is not None:
                raise KeyError(program)
            return address
        index = self.program_index(program)
        if index is None:
            raise KeyError(program)
        return index << PROGRAM_BITS | address

    def ref(self, key: int) -> str:
        """A function as the API writes it: 0x4773c0, or spel:0x4773c0 in a game with several programs."""
        program = self.program_of(key)
        return f'{program.id + ":" if program else ""}0x{key % 2**PROGRAM_BITS:x}'

    def key_of(self, ref: str) -> int:
        """The opposite of ref. ValueError or KeyError when it is not a function of this game."""
        program, colon, address = ref.rpartition(':')
        if not re.fullmatch(r'0x[0-9a-fA-F]{1,8}', address):
            raise ValueError(ref)
        return self.key(program if colon else None, int(address, 16))

    def program_of(self, key: int) -> Program | None:
        index = key >> PROGRAM_BITS
        return self.programs[index] if index < len(self.programs) else None

    def program_file(self, key: int) -> str:
        program = self.program_of(key)
        return program.file if program else ''

    def function_url(self, key: int) -> str:
        program = self.program_of(key)
        return f'/functions/{program.id + "/" if program else ""}0x{key % 2**PROGRAM_BITS:08x}'

    def search_address(self, key: int) -> str:
        """The address as it is found in the source."""
        return f'0x{key % 2**PROGRAM_BITS:x}'


def load(game_id: str) -> Game:
    known = sorted(p.parent.name for p in GAMES.glob('*/game.toml'))
    if game_id not in known:
        raise SystemExit(f'DECOMPWEB_GAME is {game_id!r}; it has to be one of: {", ".join(known)}')
    data = tomllib.loads((GAMES / game_id / 'game.toml').read_text())
    # The texts are ours and may have HTML.
    for name in ('tagline', 'about', 'not_counted'):
        data[name] = Markup(data[name])
    data['play_files'] = tuple(data.get('play_files', ()))
    data['stops'] = tuple(data.get('stops', ()))
    data['programs'] = tuple(Program(**p) for p in data.get('programs', ()))
    return Game(id=game_id, folder=GAMES / game_id, **data)
