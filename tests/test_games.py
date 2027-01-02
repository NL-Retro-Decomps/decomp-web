"""Every game's folder: its settings load and all its pages open, empty and with a build."""
import re

import pytest
from fastapi.testclient import TestClient

from decompweb import config
from decompweb.app import create_app
from decompweb.game import GAMES, load

from .conftest import TOKEN, fn, payload, post_ingest, sha

IDS = sorted(p.parent.name for p in GAMES.glob('*/game.toml'))


def test_an_unknown_game_is_refused():
    with pytest.raises(SystemExit, match='grachtenracer'):
        load('')


@pytest.mark.parametrize('game_id', IDS)
def test_every_page_opens(tmp_path, game_id):
    game = load(game_id)
    settings = config.from_env({'DECOMPWEB_GAME': game_id, 'DECOMPWEB_DATA': str(tmp_path),
                                'DECOMPWEB_INGEST_TOKEN': TOKEN, 'DECOMPWEB_SECRET_KEY': 's'})
    with TestClient(create_app(settings)) as client:
        def check():
            for path in ('/', '/functions', '/claims', '/scoreboard', '/how', '/manual'):
                page = client.get(path)
                assert page.status_code == 200, path
                assert f'{game.name} decomp</title>' in page.text
                for link in set(re.findall(r'(?:src|href)="(/[^"#]*)"', page.text)):
                    link = link.replace('&amp;', '&')
                    assert client.get(link).status_code == 200, f'{path} links to {link}'
                ids = set(re.findall(r'id="([^"]+)"', page.text))
                assert set(re.findall(r'href="#([^"]+)"', page.text)) <= ids, path
        check()
        programs = [p.id for p in game.programs] or [None]
        functions = [{**fn(0x401000 + 64 * i, 40, 'matched' if i < 2 else 'todo', name=f'F{i}'),
                      **({'program': p} if p else {})} for p in programs for i in range(3)]
        assert post_ingest(client, payload(functions, commit=sha(1))).status_code == 201
        check()


def test_browsers_check_static_files_for_a_new_version(tmp_path):
    settings = config.from_env({'DECOMPWEB_GAME': IDS[0], 'DECOMPWEB_DATA': str(tmp_path), 'DECOMPWEB_SECRET_KEY': 's'})
    with TestClient(create_app(settings)) as client:
        first = client.get('/static/site.css')
        assert first.headers['cache-control'] == 'no-cache'
        again = client.get('/static/site.css', headers={'If-None-Match': first.headers['etag']})
        assert again.status_code == 304
        # asking first would show every page in another font for a moment
        assert 'max-age=31536000' in client.get('/static/fonts/barlow.woff2').headers['cache-control']
