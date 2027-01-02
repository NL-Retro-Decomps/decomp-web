"""The claims API and the tokens for it, over HTTP."""
import re
from dataclasses import replace
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from decompweb import claims, clock, db, pulls
from decompweb.app import create_app
from decompweb.game import Program

from .conftest import GAME, csrf_of, fn, payload, post_ingest, sha, sign_in

F = ['0x401000', '0x401100', '0x401200', '0x401300']


def seed(client):
    body = payload([fn(0x401000 + 0x100 * i, 20 + i, name=f'F{i}') for i in range(4)]
                   + [fn(0x402000, 90, 'matched', 1.0)], commit=sha(1))
    assert post_ingest(client, body).status_code == 201


def make_token(client, github, login='alice', user_id=1001, name='laptop'):
    sign_in(client, github, login, user_id)
    page = client.post('/tokens', data={'csrf': csrf_of(client), 'name': name})
    assert page.headers['cache-control'] == 'no-store'
    token = re.search(r'dwc_[\w-]{43}', page.text).group(0)
    client.cookies.clear()
    return token


def call(client, token, path='', **body):
    return client.post('/api/claims' + path, json=body, headers={'Authorization': f'Bearer {token}'})


def test_the_whole_way(client, github):
    seed(client)
    alice, bob = make_token(client, github), make_token(client, github, 'bob', 1002)
    r = call(client, alice, blocks=[{'functions': F[:2]}, {'file': 'src/a.h'}], branch='work', hours=48)
    assert r.status_code == 201
    block = r.json()['claims'][1]
    assert block['functions'] == F[:2] and block['login'] == 'alice' and block['pull'] is None
    assert clock.parse(block['expires']) - clock.parse(block['created']) == timedelta(hours=48)

    r = call(client, bob, blocks=[{'range': [F[1], F[3]]}])
    assert r.status_code == 409 and 'alice' in r.json()['error']
    assert r.json()['conflicts'] == [{'function': F[1], 'login': 'alice', 'claim': block['id'],
                                      'expires': block['expires'], 'pull': None}]
    assert call(client, bob, '/release', ids=[block['id']]).status_code == 403
    assert call(client, bob, '/renew', ids=[999]).status_code == 404
    r = call(client, bob, '/free', count=10)
    assert r.status_code == 201 and r.json()['claims'][0]['functions'] == F[2:]

    listed = client.get('/api/claims').json()
    assert len(listed['claims']) == 3 and listed['limits']['claims'] == claims.MAX_BLOCKS
    assert len(client.get('/api/claims', params={'login': 'BOB'}).json()['claims']) == 1
    page = client.get('/claims').text
    assert 'src/a.h' in page and 'F0' in page and '/release"' not in page
    assert 'claimed this function' in client.get('/functions/0x00401000').text
    assert 'F0' in client.get('/functions', params={'claim': 'claimed'}).text

    assert len(call(client, alice, '/renew').json()['claims']) == 2
    assert sorted(call(client, alice, '/release').json()['released']) == [1, 2]
    assert 'Nobody has claimed it' in client.get('/functions/0x00401000').text


def test_a_withdrawn_token_stops_working(client, github, settings):
    seed(client)
    token = make_token(client, github)
    assert call(client, token, '/renew').status_code == 200
    with db.connect(settings.db_path) as c:
        assert token not in '\n'.join(c.iterdump())
    sign_in(client, github, 'bob', 1002)  # someone else can't withdraw it
    client.post('/tokens/1/withdraw', data={'csrf': csrf_of(client)})
    assert call(client, token, '/renew').status_code == 200
    sign_in(client, github)
    page = client.get('/tokens').text
    assert 'laptop' in page and token not in page
    client.post('/tokens/1/withdraw', data={'csrf': 'forged'})
    assert call(client, token, '/renew').status_code == 200
    client.post('/tokens/1/withdraw', data={'csrf': csrf_of(client)})
    r = call(client, token, '/renew')
    assert r.status_code == 401 and '/tokens' in r.json()['error']


def test_only_a_token_opens_the_api_and_only_the_api(client, github):
    seed(client)
    token = make_token(client, github)
    assert client.get('/tokens', follow_redirects=False).headers['location'] == '/login?next=%2Ftokens'
    assert client.post('/tokens', data={'name': 'x'}, follow_redirects=False).status_code == 303
    sign_in(client, github)
    for headers in ({}, {'Authorization': 'Bearer '}, {'Authorization': 'Bearer test-ingest-token'}):
        assert client.post('/api/claims/free', json={}, headers=headers).status_code == 401  # a session is no token
    client.cookies.clear()
    assert post_ingest(client, {}, token=token).status_code == 401
    assert client.get('/admin', headers={'Authorization': f'Bearer {token}'}, follow_redirects=False).status_code == 303


def test_a_token_follows_a_renamed_account(client, github):
    seed(client)
    token = make_token(client, github)
    call(client, token, blocks=[{'functions': F[:1]}])
    sign_in(client, github, 'alice-new', 1001)
    client.cookies.clear()
    assert [c['login'] for c in call(client, token, '/renew').json()['claims']] == ['alice-new']
    other = make_token(client, github, 'alice', 2002)  # somebody new takes the old login
    assert call(client, other, '/renew').json()['claims'] == []


@pytest.mark.parametrize('path, body', [
    ('', {}), ('', []), ('', {'blocks': []}), ('', {'blocks': [{}]}), ('', {'blocks': [{'functions': []}]}),
    ('', {'blocks': [{'functions': ['401000']}]}), ('', {'blocks': [{'functions': [5]}]}),
    ('', {'blocks': [{'functions': ['main:0x401000']}]}), ('', {'blocks': [{'functions': ['0x499999']}]}),
    ('', {'blocks': [{'range': [F[1], F[0]]}]}), ('', {'blocks': [{'range': [F[0]]}]}),
    ('', {'blocks': [{'functions': F[:1], 'range': F[:2]}]}), ('', {'blocks': [{'functions': F[:1]}] * 2}),
    ('', {'blocks': [{'functions': F[:1]}] * 4}), ('', {'blocks': [{'functions': F[:1]}], 'hour': 3}),
    ('', {'blocks': [{'functions': F[:1]}], 'hours': 169}), ('', {'blocks': [{'functions': F[:1]}], 'hours': True}),
    ('', {'blocks': [{'functions': F[:1]}], 'branch': 'a b'}),
    *[('', {'blocks': [{'file': f}]}) for f in ('../x.cpp', '/etc/x.cpp', 'src\\x.cpp', 'src/../x.cpp', 'src', 'a//b.cpp',
                                                '<b>.cpp', 7)],
    ('/free', {'count': 0}), ('/free', {'status': 'matched'}), ('/free', {'program': 'main'}), ('/free', {'min': '5'}), ('/free', {'max': 'x'}),
    ('/renew', {'ids': 'all'}), ('/release', {'ids': ['1']}), ('/release', {'ids': [2**70]}),
])
def test_wrong_requests_are_refused_and_change_nothing(client, github, path, body):
    seed(client)
    token = make_token(client, github)
    r = client.post('/api/claims' + path, json=body, headers={'Authorization': f'Bearer {token}'})
    assert r.status_code == 422 and r.json()['error']
    assert client.get('/api/claims').json()['claims'] == []


def test_a_body_that_is_not_json_or_too_large(client, github):
    token = make_token(client, github)
    headers = {'Authorization': f'Bearer {token}'}
    assert client.post('/api/claims', content='{', headers=headers).status_code == 400
    assert client.post('/api/claims', content=' ' * 70_000, headers=headers).status_code == 413


def test_an_admin_can_release_and_others_cannot(client, github):
    seed(client)
    token = make_token(client, github)
    call(client, token, blocks=[{'functions': F[:1]}])
    sign_in(client, github, 'bob', 1002)
    assert client.post('/claims/1/release', data={'csrf': csrf_of(client)}).status_code == 403
    sign_in(client, github, 'admin', 1)
    for page in ('/admin', '/claims', '/functions/0x00401000'):
        assert 'action="/claims/1/release"' in client.get(page).text
    client.post('/claims/1/release', data={'csrf': 'forged'})
    assert len(client.get('/api/claims').json()['claims']) == 1
    client.post('/claims/1/release', data={'csrf': csrf_of(client)})
    assert client.get('/api/claims').json()['claims'] == []


def test_functions_of_a_game_with_programs(settings, github):
    two = replace(GAME, programs=(Program('main', 'main.exe'), Program('menu', 'Menu.exe')))
    with TestClient(create_app(replace(settings, game=two), http_transport=github)) as client:
        body = payload([{**fn(0x401000, 20), 'program': p} for p in ('main', 'menu')], commit=sha(1))
        assert post_ingest(client, body).status_code == 201
        token = make_token(client, github)
        assert call(client, token, blocks=[{'functions': ['0x401000']}]).status_code == 422
        r = call(client, token, blocks=[{'functions': ['menu:0x401000']}])
        assert r.json()['claims'][0]['functions'] == ['menu:0x401000']
        assert 'claimed this function' in client.get('/functions/menu/0x00401000').text
        assert 'Nobody has claimed it' in client.get('/functions/main/0x00401000').text
        assert call(client, token, '/free', program='main').json()['claims'][0]['functions'] == ['main:0x401000']


class Pulls(httpx.MockTransport):
    """GitHub's list of open pull requests, by page."""

    def __init__(self):
        self.open, self.status, self.calls = [], 200, 0
        super().__init__(self.handle)

    def handle(self, request):
        self.calls += 1
        page = int(request.url.params['page'])
        rows = [{'number': n, 'user': {'login': who}, 'head': {'ref': branch}} for n, who, branch in self.open]
        return httpx.Response(self.status, json=rows[100 * (page - 1):100 * page])


def test_a_claim_stays_while_its_pull_request_is_open(client, github, settings):
    seed(client)
    token = make_token(client, github)
    gh = Pulls()
    call(client, token, blocks=[{'functions': F[:1]}])
    pulls.check(settings, gh)
    assert gh.calls == 0  # no claim names a branch, so there is nothing to ask
    call(client, token, blocks=[{'functions': F[1:2]}], branch='work')

    def state():
        return {c['functions'][0]: c['pull'] for c in client.get('/api/claims').json()['claims']}
    gh.open = [(i, 'someone', 'work') for i in range(100, 250)] + [(7, 'Alice', 'work'), (8, 'alice', 'other')]
    for _ in range(5):
        pulls.check(settings, gh)
        clock.advance(timedelta(hours=20))
    pulls.check(settings, gh)
    assert state() == {F[1]: 7}  # the one without a branch expired
    assert 'PR #7' in client.get('/claims').text

    gh.status = 502  # GitHub is down for two days: the claim waits
    clock.advance(timedelta(days=2))
    with pytest.raises(httpx.HTTPStatusError):
        pulls.check(settings, gh)
    assert state() == {F[1]: 7}

    gh.status = 200
    pulls.check(settings, gh)
    gh.open = []
    pulls.check(settings, gh)
    assert state() == {F[1]: None}  # closed: a day left
    clock.advance(timedelta(hours=25))
    assert state() == {}
