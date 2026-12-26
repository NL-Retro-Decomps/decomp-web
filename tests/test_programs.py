"""A game with several programs, whose functions can have the same address."""
import re
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from decompweb import db, ingest
from decompweb.app import create_app, scoped
from decompweb.game import Program

from .conftest import GAME, csrf_of, fn, payload, post_ingest, sha, sign_in

TWO = replace(GAME, programs=(Program('main', 'main.exe'), Program('menu', 'Menu.exe')))


@pytest.fixture
def client(settings, github):
    with TestClient(create_app(replace(settings, game=TWO), http_transport=github)) as c:
        yield c


def of(program, *args, **kw):
    return {**fn(*args, **kw), 'program': program}


def fill(client):
    body = payload([of('main', 0x401000, 30, 'matched', 1.0, 'Main'), of('main', 0x401100, 50),
                    of('menu', 0x401000, 20, name='Menu')], commit=sha(1))
    assert post_ingest(client, body).status_code == 201


def test_the_same_address_in_two_programs(client):
    fill(client)
    assert client.get('/api/summary').json()['game'] == {'functions': 3, 'bytes': 100}
    main, menu = (client.get(f'/functions/{p}/0x00401000').text for p in ('main', 'menu'))
    assert '30 bytes' in main and 'main.exe' in main
    assert '20 bytes' in menu and 'Menu.exe' in menu and '0x401000' in menu


def test_list_links_and_filters(client):
    fill(client)
    page = client.get('/functions').text
    assert 'href="/functions/main/0x00401000"' in page and 'href="/functions/menu/0x00401000"' in page
    assert 'data-programs="main,menu"' in page
    menu = client.get('/functions', params={'program': 'menu'}).text
    assert 'href="/functions/main/' not in menu and '1 function.' in menu
    both = client.get('/functions', params={'q': '401000'}).text
    assert '2 functions.' in both


def test_short_and_wrong_addresses(client):
    fill(client)
    r = client.get('/functions/menu/401000', follow_redirects=False)
    assert (r.status_code, r.headers['location']) == (301, '/functions/menu/0x00401000')
    for path in ('/functions/0x00401000', '/functions/other/0x00401000', '/functions/menu/0x00401100'):
        assert client.get(path).status_code == 404


def test_a_claim_is_for_one_program(client, github):
    fill(client)
    sign_in(client, github)
    r = client.post('/functions/menu/0x00401000/claim', data={'csrf': csrf_of(client)}, follow_redirects=False)
    assert (r.status_code, r.headers['location']) == (303, '/functions/menu/0x00401000')
    assert 'claimed this function' in client.get('/functions/menu/0x00401000').text
    assert re.search(r'Release or|already matches', client.get('/functions/main/0x00401000').text)


def test_the_map_keeps_programs_apart(client):
    fill(client)
    m = client.get('/api/map').json()
    at = [m['base'] + sum(m['step'][:i + 1]) for i in range(3)]
    assert at == [0x401000, 0x401100, 2**32 + 0x401000]


@pytest.mark.parametrize('game, program', [(TWO, None), (TWO, 'other'), (GAME, 'main')])
def test_a_wrong_program_is_refused(settings, game, program):
    db.init(settings)
    with pytest.raises(ingest.InvalidPayload):
        ingest.store(db.connect(settings.db_path), payload([{**fn(0x401000, 9), 'program': program}]), game)


def test_home_page_shows_each_program(client):
    fill(client)
    page = client.get('/').text
    assert 'href="/functions?program=menu">Menu.exe' in page
    assert '1 of 2' in page and '0 of 1' in page


def test_long_delphi_names_wrap_at_the_dots():
    assert scoped('DataPlayer.TSaveGame.HasWonAll') == 'DataPlayer.<wbr>TSaveGame.<wbr>HasWonAll'
    assert scoped('gm_clock.cpp') == 'gm_clock.cpp'
    assert scoped('A::B<C>') == 'A::<wbr>B&lt;C&gt;'
