"""Checked route recovery preserves catalog identities and retained history."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from test_checked_publishing import payload, put, inventory


def states(client, headers):
    response = client.get('/api/publishing/catalog', headers=headers)
    assert response.status_code == 200, response.text
    return response.json()['pages']


def move(client, headers, token, old='note', new='_note', restore=False):
    return client.post('/api/publishing/move', headers={**headers, 'If-Match': token},
        json={'previous_name': old, 'name': new, 'restore': restore})


def test_move_api_requires_authentication_and_explicit_state_precondition(client, auth_headers):
    assert client.get('/api/publishing/catalog').status_code == 401
    assert client.post('/api/publishing/move', json={}).status_code == 401
    data = {'previous_name': 'note', 'name': '_note'}
    assert client.post('/api/publishing/move', headers=auth_headers, json=data).status_code == 428
    assert client.post('/api/publishing/move', headers={**auth_headers, 'If-None-Match': '*'}, json=data).status_code == 400


def test_public_move_preserves_identity_body_hashes_aliases_and_revision(client, auth_headers):
    put(client, auth_headers)
    before, = states(client, auth_headers)
    response = move(client, auth_headers, before['state_etag'])
    assert response.status_code == 200, response.text
    after, = states(client, auth_headers)
    assert after['id'] == before['id'] and after['revision'] == before['revision'] + 1
    assert after['rendered_hash'] == before['rendered_hash']
    assert after['aliases'] == ['/note'] and after['state'] == 'public'
    assert after['state_etag'] == response.headers['etag'] != before['state_etag']
    assert client.get('/note', follow_redirects=False).headers['location'] == '/_note'
    page, = inventory(client, auth_headers)['pages']
    assert page['source_hash'] == payload()['source_hash']
    assert page['renderer_fingerprint'] == payload()['renderer_fingerprint']
    assert move(client, auth_headers, before['state_etag']).status_code == 412


def test_deleted_move_keeps_tombstone_then_new_publication_restores_same_identity(client, auth_headers):
    published = put(client, auth_headers)
    before, = states(client, auth_headers)
    assert client.delete('/api/publishing/publication/note', headers={**auth_headers, 'If-Match': published.headers['etag']}).status_code == 200
    assert inventory(client, auth_headers)['pages'] == []
    deleted, = states(client, auth_headers)
    assert deleted['state'] == 'deleted' and deleted['state_etag'] != before['state_etag']
    assert move(client, auth_headers, before['state_etag']).status_code == 412
    preview = client.post('/api/routes/preview', headers=auth_headers,
        json=[{'name': '_note', 'previous_name': 'note'}]).json()
    assert preview['valid']
    response = move(client, auth_headers, deleted['state_etag'])
    assert response.status_code == 200 and response.json()['state'] == 'deleted'
    assert client.get('/note').status_code == client.get('/_note').status_code == 404
    created = put(client, auth_headers, payload('_note', content='Updated local content', aliases=['/note']))
    assert created.status_code == 201
    restored, = states(client, auth_headers)
    assert restored['id'] == before['id'] and restored['revision'] == 3
    assert 'Updated local content' in client.get('/_note').text


def test_explicit_restore_can_reexpose_a_deleted_body_without_reassigning_identity(client, auth_headers):
    response = put(client, auth_headers)
    client.delete('/api/publishing/publication/note', headers={**auth_headers, 'If-Match': response.headers['etag']})
    deleted, = states(client, auth_headers)
    result = move(client, auth_headers, deleted['state_etag'], new='note', restore=True)
    assert result.status_code == 200 and result.json()['id'] == deleted['id']
    assert result.json()['state'] == 'public' and 'First' in client.get('/note').text


@pytest.mark.parametrize('destination', ['taken', 'api/blocked', '../escape'])
def test_invalid_or_owned_destination_leaves_both_identities_unchanged(client, auth_headers, destination):
    put(client, auth_headers)
    put(client, auth_headers, payload('taken', content='Other identity'))
    before = states(client, auth_headers)
    source = next(item for item in before if item['pub_name'] == 'note.html')
    response = move(client, auth_headers, source['state_etag'], new=destination)
    assert response.status_code in {400, 409}
    assert states(client, auth_headers) == before


def test_competing_moves_have_one_winner_and_one_stale_token(client, auth_headers):
    put(client, auth_headers)
    source, = states(client, auth_headers)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda name: move(client, auth_headers, source['state_etag'], new=name), ['one', 'two']))
    assert sorted(response.status_code for response in responses) == [200, 412]
    after, = states(client, auth_headers)
    assert after['id'] == source['id'] and after['revision'] == 2


def test_failed_revision_rolls_back_route_visibility_and_state_token(client, auth_headers, monkeypatch):
    from prettynb_web.api.catalog import PublicationStore
    put(client, auth_headers)
    before = states(client, auth_headers)
    original = PublicationStore._revision
    async def fail(self, *args):
        await original(self, *args)
        raise OSError('simulated revision failure')
    monkeypatch.setattr(PublicationStore, '_revision', fail)
    assert move(client, auth_headers, before[0]['state_etag']).status_code == 500
    assert states(client, auth_headers) == before
    assert 'First' in client.get('/note').text and client.get('/_note').status_code == 404


def test_catalog_and_move_tokens_do_not_cross_notebook_ownership(client, auth_headers):
    from test_notebook_ownership import writer, create
    put(client, auth_headers)
    private, = states(client, auth_headers)
    user_id, headers = writer(client, auth_headers, 'scoped-writer')
    create(client, auth_headers, 'scoped', user_id)
    headers = {**headers, 'X-PRETTYNB-Notebook': 'scoped'}
    assert states(client, headers) == []
    assert move(client, headers, private['state_etag'], new='n/scoped/note').status_code == 404
    put(client, headers, payload('n/scoped/note'))
    selected, = states(client, headers)
    assert selected['id'] != private['id']
    assert move(client, headers, selected['state_etag'], old='n/scoped/note', new='outside').status_code == 409
    assert states(client, auth_headers) == [private]
