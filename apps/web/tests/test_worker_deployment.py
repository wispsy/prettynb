"""Exercise real processes, shared state, bootstrap races and stale writes."""

import hashlib
import os
import signal
import socket
import sqlite3
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path

import pytest
from prettynb._internal import http
from prettynb_web.api import schema

WEB_ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def server(tmp_path):
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    # Test-only middleware identifies the worker that served each response.
    (tmp_path / 'worker_fixture.py').write_text('''from prettynb_web.main import api as application
import os
async def api(scope, receive, send):
    async def identify(event):
        if event['type'] == 'http.response.start':
            event = {**event, 'headers': [*event.get('headers', ()),
                (b'x-test-worker', str(os.getpid()).encode('ascii'))]}
        await send(event)
    await application(scope, receive, identify)
''')
    state = tmp_path / 'state'
    environment = {**os.environ, 'JWT_SECRET': 'worker-test-jwt-secret-32-bytes-xxxx',
                   'JWT_ALGO': 'HS256', 'PRETTYNB_DATA_DIR': str(state),
                   'PRETTYNB_DATABASE_URL': f'sqlite://{state / "db.sqlite3"}',
                   'PRETTYNB_ALLOWED_HOSTS': '127.0.0.1', 'PRETTYNB_ASSET_MODE': 'local',
                   'PRETTYNB_URL_PREFIX': '', 'PRETTYNB_BOOTSTRAP_TOKEN': 'worker-test-bootstrap-token-32-bytes',
                   'PYTHONPATH': os.pathsep.join(filter(None, (str(tmp_path), str(WEB_ROOT), os.environ.get('PYTHONPATH'))))}
    with (tmp_path / 'server.log').open('w') as log:
        run = ('import asyncio, sys; from prettynb_web.launch import run_server; '
               'raise SystemExit(asyncio.run(run_server(int(sys.argv[1]), 4, application="worker_fixture:api")))')
        process = subprocess.Popen([sys.executable, '-c', run, str(port)], cwd=WEB_ROOT,
                                   env=environment, stdout=log, stderr=log, start_new_session=True)
        base = f'http://127.0.0.1:{port}'
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                if process.poll() is not None: break
                try:
                    ready = http.get(base + '/healthz', timeout=1).status_code == 200
                except http.RequestException:
                    ready = False
                if ready:
                    yield base
                    return
                time.sleep(0.05)
            pytest.fail('Four-worker startup failed: ' + (tmp_path / 'server.log').read_text()[-6000:])
        finally:
            if process.poll() is None:
                process.terminate()
                try: process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)


def publication(body):
    digest = hashlib.sha256(body.encode()).hexdigest()
    return {'name': 'shared', 'content': body, 'source_hash': digest,
            'rendered_hash': digest, 'renderer_fingerprint': 'f' * 64}


def all_workers_read(base, expected):
    seen = set()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(lambda _: http.get(base + '/shared', timeout=5), range(8)))
        for response in responses:
            assert response.status_code == 200 and expected in response.text
            seen.add(response.headers['X-Test-Worker'])
        if len(seen) == 4:
            return seen
        time.sleep(0.05)
    assert len(seen) == 4, 'Requests did not exercise all four workers'


@pytest.mark.skipif(os.name != 'posix', reason='Supported web deployment is Linux/POSIX')
@pytest.mark.parametrize('legacy', [False, True])
def test_four_workers_coordinate_startup_claims_and_checked_writes(tmp_path, legacy):
    state = tmp_path / 'state'
    state.mkdir()
    database = state / 'db.sqlite3'
    if legacy:
        with closing(sqlite3.connect(database)) as connection:
            for statement in schema.BASE_SCHEMA: connection.execute(statement)
            connection.commit()
        (state / 'pages').mkdir()
        (state / 'pages/legacy.html').write_text('<p>Legacy survives</p>')
    with server(tmp_path) as base:
        password = 'worker-test-password-123'
        def claim(index):
            return http.post(base + '/api/users', json={'username': f'owner-{index}', 'password_hash': password},
                                 headers={'X-PRETTYNB-Bootstrap-Token': 'worker-test-bootstrap-token-32-bytes'}, timeout=10)
        with ThreadPoolExecutor(max_workers=8) as pool: claims = list(pool.map(claim, range(8)))
        assert sorted(response.status_code for response in claims) == [200] + [401] * 7
        owner = next(response.json()['username'] for response in claims if response.status_code == 200)
        login = http.post(base + '/api/token', data={'username': owner, 'password': password}, timeout=5)
        assert login.status_code == 200
        headers = {'Authorization': 'Bearer ' + login.json()['access_token']}
        initial = http.put(base + '/api/publishing/publication', json=publication('<p>First</p>'),
                               headers={**headers, 'If-None-Match': '*'}, timeout=5)
        assert initial.status_code == 201, initial.text
        etag = initial.headers['ETag']
        def write(index):
            return http.put(base + '/api/publishing/publication', json=publication(f'<p>Winner {index}</p>'),
                                headers={**headers, 'If-Match': etag}, timeout=10)
        with ThreadPoolExecutor(max_workers=8) as pool: writes = list(pool.map(write, range(8)))
        assert sorted(response.status_code for response in writes) == [200] + [412] * 7
        winner = next(index for index, response in enumerate(writes) if response.status_code == 200)
        workers = all_workers_read(base, f'Winner {winner}')
        if not legacy:
            stopped = min(workers)
            os.kill(int(stopped), signal.SIGKILL)
            recovered = all_workers_read(base, f'Winner {winner}')
            assert len(recovered - workers) == 1 and stopped not in recovered
        if legacy: assert 'Legacy survives' in http.get(base + '/legacy', timeout=5).text
        with closing(sqlite3.connect(database)) as connection:
            assert connection.execute('SELECT COUNT(*) FROM prettynb_schema_migrations').fetchone()[0] == schema.CURRENT_VERSION
            assert connection.execute("SELECT current_revision FROM prettynb_notes WHERE canonical_route='/shared'").fetchone()[0] == 2
            assert connection.execute('SELECT COUNT(*) FROM user').fetchone()[0] == 1
        migrations = sorted((state / 'migration-backups').glob('*')) if legacy else []
        assert len(migrations) == (1 if legacy else 0)
    with server(tmp_path) as base:
        all_workers_read(base, f'Winner {winner}')
        if legacy:
            assert sorted((state / 'migration-backups').glob('*')) == migrations
