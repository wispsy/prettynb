"""Build-job smoke: generated Compose startup, owner claim, publication and restart."""

import json
from dataclasses import replace
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from prettynb._internal.deployment import DeploySpec, write_bundle
from prettynb._internal.backups import backup_site, restore_site


def run(*arguments):
    return subprocess.run(arguments, check=True, text=True, capture_output=True, timeout=90).stdout.strip()


def smoke(revision):
    with tempfile.TemporaryDirectory(prefix='prettynb-container-smoke-') as temporary:
        root = Path(temporary)
        state = root / 'state'
        state.mkdir(mode=0o700)
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        environment = root / 'environment'
        environment.write_text(f'''PRETTYNB_DATA_DIR=/var/lib/prettynb
PRETTYNB_DATABASE_URL=sqlite:///var/lib/prettynb/db.sqlite3
PRETTYNB_ALLOWED_HOSTS=notes.example.com,127.0.0.1
PRETTYNB_ASSET_MODE=local
PRETTYNB_URL_PREFIX=
PRETTYNB_PORT={port}
PRETTYNB_WORKERS=4
JWT_ALGO=HS256
JWT_SECRET=synthetic-container-jwt-secret-32-bytes
PRETTYNB_BOOTSTRAP_TOKEN=synthetic-container-bootstrap-32-bytes
''')
        environment.chmod(0o600)
        spec = DeploySpec(revision, 'notes.example.com', checkout=Path.cwd(), data_dir=state,
                          env_file=environment, backup_dir=root / 'backups', port=port,
                          service='prettynb-smoke-' + str(os.getpid()))
        output = root / 'bundle'
        write_bundle(spec, output, profile='container')
        image = 'prettynb:' + revision
        run('docker', 'run', '--rm', '--network', 'none', '--entrypoint', 'python', image,
            '-c', "from importlib.util import find_spec; from importlib.metadata import version; "
            "assert all(find_spec(name) is None for name in ('fastapi', 'starlette')); "
            "assert version('expose-api') == '0.2.0'")
        compose = ['docker', 'compose', '--file', str(output / 'compose.json')]
        active_compose = compose
        # Ownership changes are confined to this disposable synthetic fixture.
        def ownership(uid, gid):
            run('docker', 'run', '--rm', '--network', 'none', '--user', '0:0', '--entrypoint', 'python',
                '--mount', f'type=bind,source={state},target=/fixture', image,
                '-c', f'import os; [(os.chown(p, {uid}, {gid})) for p in ["/fixture", *[os.path.join(r,n) for r,ds,fs in os.walk("/fixture") for n in ds+fs]]]')
        def request(path, *, data=None, headers=None, method=None):
            with urlopen(Request(f'http://127.0.0.1:{port}' + path, data=data, headers=headers or {}, method=method), timeout=5) as response:
                return response.read()
        def healthy():
            deadline = time.monotonic() + 45
            while time.monotonic() < deadline:
                try:
                    if json.loads(request('/healthz')) == {'status': 'ok'}:
                        return
                except (URLError, ValueError):
                    pass
                time.sleep(0.2)
            raise AssertionError('Container never became healthy.')
        ownership(10001, 10001)
        try:
            run(*compose, 'config', '--quiet')
            run(*compose, 'up', '--detach', '--no-build', '--pull', 'never')
            healthy()
            try:
                request('/healthz', headers={'Host': 'untrusted.example'})
                raise AssertionError('Untrusted host accepted.')
            except HTTPError as error:
                assert error.code == 400
            request('/api/users', data=json.dumps({'username': 'owner', 'password_hash': 'synthetic-password-123'}).encode(),
                    headers={'Content-Type': 'application/json', 'X-PRETTYNB-Bootstrap-Token': 'synthetic-container-bootstrap-32-bytes'})
            token = json.loads(request('/api/token', data=urlencode({'username': 'owner', 'password': 'synthetic-password-123'}).encode(),
                                       headers={'Content-Type': 'application/x-www-form-urlencoded'}))['access_token']
            revoked = token
            request('/api/users/me', data=json.dumps({'password_hash': 'replacement-password-123'}).encode(),
                    headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
            token = json.loads(request('/api/token', data=urlencode({'username': 'owner', 'password': 'replacement-password-123'}).encode(),
                                       headers={'Content-Type': 'application/x-www-form-urlencoded'}))['access_token']
            headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
            request('/api/publishment', data=json.dumps({'name': 'persistent', 'content': '<p>Container survives</p>'}).encode(), headers=headers)
            for _ in range(2):
                run(*compose, 'up', '--detach', '--no-build', '--pull', 'never')
                run(*compose, 'restart')
                healthy()
                assert b'Container survives' in request('/persistent')
                assert json.loads(request('/api/users/me', headers={'Authorization': 'Bearer ' + token}))['username'] == 'owner'
            run(*compose, 'stop')
            checkpoint = root / 'checkpoint'
            backup_site(spec, checkpoint, profile='container', apply=True)
            restored = restore_site(spec, checkpoint, root / 'restored', profile='container', apply=True)
            recovered_spec = replace(spec, data_dir=Path(restored['state']), env_file=Path(restored['environment']))
            recovered_bundle = root / 'recovered-bundle'
            write_bundle(recovered_spec, recovered_bundle, profile='container')
            active_compose = ['docker', 'compose', '--file', str(recovered_bundle / 'compose.json')]
            run(*active_compose, 'up', '--detach', '--no-build', '--pull', 'never')
            healthy()
            assert b'Container survives' in request('/persistent')
            assert json.loads(request('/api/users/me', headers={'Authorization': 'Bearer ' + token}))['username'] == 'owner'
            try:
                request('/api/users/me', headers={'Authorization': 'Bearer ' + revoked})
                raise AssertionError('Revoked credentials were restored as active.')
            except HTTPError as error:
                assert error.code == 401
            assert (state / 'db.sqlite3').exists()
            print('Container smoke passed: generated Compose, four workers, host filtering, owner claim, publication, reruns, two restarts and verified stopped-site restore with token revocation.')
        except Exception:
            print(run('docker', 'logs', '--tail', '100', spec.service), file=sys.stderr)
            raise
        finally:
            run(*active_compose, 'down', '--timeout', '10')
            ownership(os.getuid(), os.getgid())


if __name__ == '__main__':
    smoke(sys.argv[1])
