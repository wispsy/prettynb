"""Installed CLI and shared client lifecycle against the actual checked server."""

import json
from pathlib import Path
from dataclasses import replace

import pytest
from prettynb.cli import cli
from test_publishing_client import notebook, publishing_transport
from test_checked_publishing import payload, put


@pytest.fixture
def published(notebook, publishing_transport):
    notebook.post_commits_to_web_api(mode='checked')
    return notebook


def catalog(client, headers):
    return client.get('/api/publishing/catalog', headers=headers).json()['pages']


def test_deleted_route_move_and_republish_retain_identity_and_acknowledged_receipts(published, client, auth_headers):
    before, = catalog(client, auth_headers)
    plan = published.remote.plan_delete('note')
    checkpoint = Path(published.NOTE_PATH) / '.prettynb' / 'sync.json'
    original = checkpoint.read_bytes()
    assert plan.preview()['dry_run'] and checkpoint.read_bytes() == original
    published.remote.execute(plan)
    deleted, = published.remote.list(include_deleted=True)['pages']
    assert deleted['state'] == 'deleted' and published.remote.list()['page_count'] == 0
    move = published.remote.plan_move('note', '_note')
    assert move.preview()['pages'][0]['identity'] == before['id']
    published.remote.execute(move)
    root = Path(published.NOTE_PATH)
    (root / 'note.md').rename(root / '_note.md')
    published.open_md()
    published.post_commits_to_web_api(mode='checked')
    after, = catalog(client, auth_headers)
    assert after['id'] == before['id'] and after['pub_name'] == '_note.html'
    assert after['revision'] == 3
    saved = json.loads(checkpoint.read_text())['targets'][published.API_BASE]['pages']
    assert set(saved) == {'_note.html'}


def test_stale_remote_plan_and_changed_local_snapshot_fail_before_delete(published, client, auth_headers, publishing_transport):
    plan = published.remote.plan_delete('note')
    public = client.get('/api/publishing/inventory', headers=auth_headers).json()['pages'][0]
    put(client, auth_headers, payload(content='Concurrent remote change'), public['etag'])
    writes = len([call for call in publishing_transport.calls if call[0] == 'DELETE'])
    with pytest.raises(ValueError, match='changed'):
        published.remote.execute(plan)
    assert len([call for call in publishing_transport.calls if call[0] == 'DELETE']) == writes
    fresh = published.remote.plan_delete('note')
    (Path(published.NOTE_PATH) / 'note.md').write_text('#public\nNew local content')
    with pytest.raises(ValueError, match='local notebook'):
        published.remote.execute(fresh)
    assert client.get('/note').status_code == 200


def test_prune_deletes_only_remote_orphans_without_uploading_local_changes(published, client, auth_headers, publishing_transport):
    put(client, auth_headers, payload('orphan'))
    path = Path(published.NOTE_PATH) / 'note.md'
    path.write_text('#public\nChanged local body')
    plan = published.remote.plan_prune()
    assert [action.name for action in plan.pages] == ['orphan.html']
    publishing_transport.calls.clear()
    published.remote.execute(plan)
    assert not any(method == 'PUT' for method, _ in publishing_transport.calls)
    assert client.get('/orphan').status_code == 404
    assert 'Changed local body' not in client.get('/note').text


def test_forged_prune_cannot_delete_a_current_local_claim(published):
    source = published.remote.plan_delete('note').pages[0]
    plan = published.remote.plan_prune()
    with pytest.raises(ValueError, match='currently claimed'):
        published.remote.execute(replace(plan, pages=(source,)))


def test_cli_preview_is_read_only_and_apply_is_explicit(published, client, auth_headers, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / "tests"))
    from cli_runner import CliRunner
    monkeypatch.setattr('prettynb.cli.Notebook', lambda **kwargs: published)
    runner = CliRunner()
    for args in (
        ['remote', 'list', '--json'],
        ['remote', 'diff', '--json'],
        ['remote', 'delete', 'note', '--dry-run', '--json'],
        ['remote', 'move', 'note', '_note', '--json'],
        ['remote', 'prune', '--json'],
    ):
        result = runner.invoke(cli, args)
        assert result.exit_code == 0, (args, result.output, result.exception)
        assert json.loads(result.stdout)['dry_run']
        assert client.get('/note').status_code == 200
    invalid = runner.invoke(cli, ['remote', 'delete', 'note', '--apply', '--dry-run'])
    assert invalid.exit_code == 1 and client.get('/note').status_code == 200
    result = runner.invoke(cli, ['remote', 'delete', 'note', '--apply', '--json'])
    assert result.exit_code == 0, (result.output, result.exception)
    assert json.loads(result.stdout)['dry_run'] is False
    assert client.get('/note').status_code == 404


def test_catalog_recovery_requires_explicit_server_capabilities(published, monkeypatch):
    from api import publishing_api
    async def old_capabilities():
        return {'protocol': 'revision-1', 'content_hashes': True, 'checked_publications': True,
                'checked_images': True, 'single_notebook': True}
    monkeypatch.setattr(publishing_api, 'capabilities', old_capabilities)
    assert published.remote.list()['page_count'] == 1
    with pytest.raises(ValueError, match='update the deployed server'):
        published.remote.plan_move('note', '_note')


@pytest.mark.parametrize('change', [
    {'state_etag': 'W/"weak"'}, {'state': 'unknown'}, {'revision': True},
    {'notebook_id': '00000000-0000-0000-0000-000000000000'},
])
def test_invalid_catalog_states_cannot_authorize_moves(published, monkeypatch, change):
    from api import publishing_api
    original = publishing_api.catalog_inventory
    async def altered(request):
        result = await original(request)
        result['pages'][0].update(change)
        return result
    monkeypatch.setattr(publishing_api, 'catalog_inventory', altered)
    with pytest.raises(ValueError, match='catalog'):
        published.remote.plan_move('note', '_note')


def test_lost_move_response_keeps_receipts_and_never_replays_mutation(published, client, auth_headers, monkeypatch):
    from prettynb._internal import http
    checkpoint = Path(published.NOTE_PATH) / '.prettynb' / 'sync.json'
    before = checkpoint.read_bytes()
    plan = published.remote.plan_move('note', '_note')
    original = http.post
    attempts = []
    def interrupted(url, **kwargs):
        response = original(url, **kwargs)
        if url.endswith('/api/publishing/move'):
            attempts.append(url)
            raise http.ConnectionError('response lost after commit')
        return response
    monkeypatch.setattr(http, 'post', interrupted)
    with pytest.raises(http.ConnectionError):
        published.remote.execute(plan)
    assert len(attempts) == 1 and checkpoint.read_bytes() == before
    moved, = catalog(client, auth_headers)
    assert moved['pub_name'] == '_note.html' and moved['revision'] == 2
