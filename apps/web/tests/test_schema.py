import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from stat import S_IMODE

from auth_crypto import encode_jwt
from expose_interface import CommandError
import pytest
from prettynb_web import launch
from prettynb_web.api import auth_api, schema
from starlette.testclient import TestClient
from prettynb_web.main import create_app

# Fixtures made with the 0.3.0 credential dependencies and the test-only signing secret.
LEGACY_PASSWORD_HASH = "$2b$12$3oigga0hhpw88ZuEXK7fPuXseW.gJne7Os85U2KUTgbo7P/PJdDuG"
LEGACY_SESSION = (
    "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJzdWIiOiIxIiwidXNlcm5hbWUiOiJvd25lciIsInRva191dWlkIjoiZXhpc3RpbmctdG9rZW4tc3RhdGUiLCJpYXQiOjE3MDAwMDAwMDAs"
    "ImV4cCI6MjEwMDAwMDAwMH0.Pm8SKERh1zuuInPX7Slcos7Uf6ErqYGU5SWz0gMQ0EA"
)


def seed_legacy(database, credentials):
    password = LEGACY_PASSWORD_HASH
    with closing(sqlite3.connect(database)) as connection:
        connection.executescript('''
            CREATE TABLE "user" (
                "id" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
                "username" VARCHAR(50) NOT NULL UNIQUE,
                "password_hash" VARCHAR(128) NOT NULL,
                "tok_uuid" TEXT NOT NULL
            );
            CREATE TABLE "formsubmission" (
                "id" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
                "form_name" VARCHAR(64) NOT NULL,
                "payload" JSON NOT NULL,
                "created_at" TIMESTAMP NOT NULL
            );
        ''')
        connection.execute('INSERT INTO "user" VALUES (?, ?, ?, ?)', [1, credentials["username"], password, "existing-token-state"])
        connection.execute('INSERT INTO "user" VALUES (?, ?, ?, ?)', [4, "reader", password, "other-token-state"])
        connection.execute('INSERT INTO "formsubmission" VALUES (?, ?, ?, ?)', [7, "contact", json.dumps({"email_message": "Preserve café"}), "2026-10-01 12:00:00+00:00"])
        connection.commit()
    return password


def legacy_rows(database):
    with closing(sqlite3.connect(database)) as connection:
        return {
            "users": connection.execute('SELECT * FROM "user" ORDER BY id').fetchall(),
            "messages": connection.execute('SELECT * FROM "formsubmission" ORDER BY id').fetchall(),
            "sequences": connection.execute("SELECT * FROM sqlite_sequence ORDER BY name").fetchall(),
        }


def token(token_id):
    now = datetime.now(UTC)
    claims = {"sub": "1", "tok_uuid": token_id, "iat": int(now.timestamp()),
              "exp": int((now + timedelta(hours=1)).timestamp())}
    return encode_jwt(claims, auth_api.JWT_SECRET.encode("utf-8"))


def test_legacy_upgrade_preserves_state_tokens_messages_and_backup(tmp_path, web_storage, root_credentials, bootstrap_headers):
    database = tmp_path / "legacy.sqlite3"
    seed_legacy(database, root_credentials)
    before = legacy_rows(database)
    (web_storage.pages / "legacy.html").write_text("Legacy body {{ 7 * 7 }}")
    app = create_app(db_url=f"sqlite://{database}")
    with TestClient(app) as client:
        assert client.get("/api/users/me", headers={"Authorization": f"Bearer {LEGACY_SESSION}"}).json()["id"] == 1
        revoked = client.get("/api/users/me", headers={"Authorization": f"Bearer {token('superseded-token-state')}"})
        assert revoked.status_code == 401
        assert "revoked" in revoked.json()["detail"]
        inbox = client.get("/api/forms/contact/submissions", headers={"Authorization": f"Bearer {token('existing-token-state')}"})
        assert inbox.json()[0]["id"] == 7
        assert inbox.json()[0]["payload"]["email_message"] == "Preserve café"
        assert inbox.json()[0]["created_at"] == "2026-10-01T12:00:00+00:00"
        assert "{{ 7 * 7 }}" in client.get("/legacy").text
        assert client.post("/api/users", json={"username": "new-owner", "password_hash": "another sufficiently long password"}, headers=bootstrap_headers).status_code == 401
        report = app.state.schema_migration
        assert report["version"] == schema.CURRENT_VERSION
    assert legacy_rows(database) == before
    backup = Path(report["backup_path"])
    assert S_IMODE(backup.stat().st_mode) == 0o600
    assert report["backup_sha256"] == hashlib.sha256(backup.read_bytes()).hexdigest()
    assert legacy_rows(backup) == before
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT version, name, backup_path FROM prettynb_schema_migrations ORDER BY version").fetchall() == [(number, name, str(backup)) for number, name in schema.MIGRATION_NAMES.items()]
    with TestClient(create_app(db_url=f"sqlite://{database}")) as restarted:
        assert restarted.app.state.schema_migration["backup_path"] is None
        assert restarted.get("/healthz").status_code == 200
    assert list(backup.parent.glob("*.sqlite3")) == [backup]


def test_existing_owner_recovery_revokes_sessions_and_scoped_tokens(
    tmp_path, web_storage, root_credentials, monkeypatch,
):
    database = tmp_path / "legacy.sqlite3"
    seed_legacy(database, root_credentials)
    legacy_headers = {"Authorization": f"Bearer {LEGACY_SESSION}"}
    with TestClient(create_app(db_url=f"sqlite://{database}")) as client:
        assert client.get("/api/users/me", headers=legacy_headers).status_code == 200
        old_login = {"username": root_credentials["username"], "password": root_credentials["password_hash"]}
        assert client.post("/api/token", data=old_login).status_code == 401
        scoped = client.post("/api/credentials", headers=legacy_headers, json={"scopes": ["publish"]})
        assert scoped.status_code == 201
        scoped_headers = {"Authorization": "Bearer " + scoped.json()["access_token"]}
        assert client.get("/api/publishing/inventory", headers=scoped_headers).status_code == 200

    before = legacy_rows(database)
    replacement = "replacement passphrase"
    monkeypatch.setattr(launch.getpass, "getpass", lambda _prompt: replacement)
    launch.reset_password(database=database, username=root_credentials["username"])
    after = legacy_rows(database)
    assert after["users"][0][2].startswith("$scrypt$")
    assert after["users"][1:] == before["users"][1:]
    assert after["messages"] == before["messages"]

    with TestClient(create_app(db_url=f"sqlite://{database}")) as client:
        assert client.get("/api/users/me", headers=legacy_headers).status_code == 401
        assert client.get("/api/publishing/inventory", headers=scoped_headers).status_code == 401
        assert client.post("/api/token", data=old_login).status_code == 401
        response = client.post("/api/token", data={**old_login, "password": replacement})
        assert response.status_code == 200
        headers = {"Authorization": "Bearer " + response.json()["access_token"]}
        assert client.get("/api/users/me", headers=headers).json()["id"] == 1


def test_local_password_reset_refuses_missing_database_and_confirmation_mismatch(
    tmp_path, root_credentials, monkeypatch,
):
    database = tmp_path / "missing.sqlite3"
    replacement = "replacement passphrase"
    monkeypatch.setattr(launch.getpass, "getpass", lambda _prompt: replacement)
    with pytest.raises(CommandError, match="selected site database"):
        launch.reset_password(database=database, username=root_credentials["username"])
    assert not database.exists()

    seed_legacy(database, root_credentials)
    before = legacy_rows(database)
    responses = iter((replacement, "different passphrase"))
    monkeypatch.setattr(launch.getpass, "getpass", lambda _prompt: next(responses))
    with pytest.raises(CommandError, match="do not match"):
        launch.reset_password(database=database, username=root_credentials["username"])
    assert legacy_rows(database) == before


def test_fresh_database_records_version_without_unnecessary_backup(tmp_path, web_storage):
    database = tmp_path / "fresh.sqlite3"
    with TestClient(create_app(db_url=f"sqlite://{database}")) as client:
        assert client.app.state.schema_migration == {"version": schema.CURRENT_VERSION, "backup_path": None, "backup_sha256": None}
        assert client.get("/healthz").status_code == 200
    assert not (tmp_path / "migration-backups").exists()


def test_failed_schema_changes_roll_back_and_leave_backup(tmp_path, web_storage, root_credentials, monkeypatch):
    database = tmp_path / "legacy.sqlite3"
    seed_legacy(database, root_credentials)
    before = legacy_rows(database)
    async def fail_migration(connection, version):
        await connection.execute("CREATE TABLE transient_upgrade (id INTEGER)")
        raise RuntimeError("simulated schema failure")
    monkeypatch.setattr(schema, "_apply_migration", fail_migration)
    with pytest.raises(RuntimeError, match="simulated schema failure"):
        with TestClient(create_app(db_url=f"sqlite://{database}")):
            pass
    assert legacy_rows(database) == before
    with closing(sqlite3.connect(database)) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "transient_upgrade" not in tables
    assert "prettynb_schema_migrations" not in tables
    backup, = (tmp_path / "migration-backups").glob("*.sqlite3")
    assert legacy_rows(backup) == before


@pytest.mark.parametrize("version,name", [(999, "future-schema"), (0, "base-schema"), (1, "unexpected-name")])
def test_unknown_or_inconsistent_history_refuses_startup(tmp_path, web_storage, version, name):
    database = tmp_path / "history.sqlite3"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE prettynb_schema_migrations (version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT, backup_path TEXT, backup_sha256 TEXT)")
        connection.execute("INSERT INTO prettynb_schema_migrations (version, name) VALUES (?, ?)", [version, name])
        connection.commit()
    with pytest.raises(RuntimeError, match="schema version|migration history"):
        with TestClient(create_app(db_url=f"sqlite://{database}")):
            pass
    assert not (tmp_path / "migration-backups").exists()


def test_incompatible_legacy_schema_is_backed_up_and_not_replaced(tmp_path, web_storage):
    database = tmp_path / "unsupported.sqlite3"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute('CREATE TABLE "user" (id INTEGER PRIMARY KEY, username TEXT)')
        connection.execute('INSERT INTO "user" VALUES (1, "preserve")')
        connection.commit()
    with pytest.raises(RuntimeError, match="Unsupported legacy user schema"):
        with TestClient(create_app(db_url=f"sqlite://{database}")):
            pass
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute('SELECT * FROM "user"').fetchall() == [(1, "preserve")]
        assert connection.execute("SELECT name FROM sqlite_master WHERE name='prettynb_schema_migrations'").fetchall() == []
    assert len(list((tmp_path / "migration-backups").glob("*.sqlite3"))) == 1


def test_backup_failure_prevents_schema_changes(tmp_path, web_storage, root_credentials, monkeypatch):
    database = tmp_path / "legacy.sqlite3"
    seed_legacy(database, root_credentials)
    before = legacy_rows(database)
    def failed_backup(*args):
        raise OSError("backup storage unavailable")
    monkeypatch.setattr(schema, "_backup", failed_backup)
    with pytest.raises(OSError, match="backup storage unavailable"):
        with TestClient(create_app(db_url=f"sqlite://{database}")):
            pass
    assert legacy_rows(database) == before


def test_backup_includes_committed_wal_rows(tmp_path, web_storage, root_credentials):
    database = tmp_path / "wal.sqlite3"
    seed_legacy(database, root_credentials)
    with closing(sqlite3.connect(database)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute('UPDATE "user" SET tok_uuid=? WHERE id=1', ["committed-wal-token"])
        writer.commit()
        with TestClient(create_app(db_url=f"sqlite://{database}")) as client:
            backup = client.app.state.schema_migration["backup_path"]
        assert legacy_rows(backup)["users"][0][3] == "committed-wal-token"


def test_migration_backup_symlink_is_refused(tmp_path, web_storage, root_credentials):
    database = tmp_path / "legacy.sqlite3"
    seed_legacy(database, root_credentials)
    (tmp_path / "outside").mkdir()
    (tmp_path / "migration-backups").symlink_to(tmp_path / "outside", target_is_directory=True)
    with pytest.raises(RuntimeError, match="must not be a symlink"):
        with TestClient(create_app(db_url=f"sqlite://{database}")):
            pass
    assert list((tmp_path / "outside").iterdir()) == []


def test_non_sqlite_profile_requires_a_support_decision():
    with pytest.raises(RuntimeError, match="requires a SQLite"):
        create_app(db_url="postgres://localhost/unsupported")


def test_incomplete_current_history_is_not_accepted(tmp_path, web_storage):
    database = tmp_path / "history.sqlite3"
    with closing(sqlite3.connect(database)) as connection:
        connection.execute("CREATE TABLE prettynb_schema_migrations (version INTEGER PRIMARY KEY, name TEXT)")
        connection.execute("INSERT INTO prettynb_schema_migrations VALUES (1, 'base-schema')")
        connection.commit()
    with pytest.raises(RuntimeError, match="Invalid migration history schema"):
        with TestClient(create_app(db_url=f"sqlite://{database}")):
            pass


def test_partial_backup_failure_removes_incomplete_file(tmp_path, web_storage, root_credentials, monkeypatch):
    database = tmp_path / "legacy.sqlite3"
    seed_legacy(database, root_credentials)
    from backpack_store import snapshots
    real_connect = snapshots.sqlite3.connect
    def fail_destination(path, *args, **kwargs):
        if isinstance(path, Path) and path.parent.name == "migration-backups":
            raise OSError("cannot open backup destination")
        return real_connect(path, *args, **kwargs)
    monkeypatch.setattr(snapshots.sqlite3, "connect", fail_destination)
    with pytest.raises(RuntimeError, match="Migration database backup failed"):
        with TestClient(create_app(db_url=f"sqlite://{database}")):
            pass
    assert list((tmp_path / "migration-backups").iterdir()) == []


def test_snapshot_facility_preserves_consumer_prefix_and_receipt(tmp_path, monkeypatch):
    from backpack_store import SnapshotReceipt
    database = tmp_path / "Notes.sqlite3"
    destination = tmp_path / "migration-backups" / "snapshot.sqlite3"
    calls = []
    def snapshot(source, directory, *, prefix):
        calls.append((source, directory, prefix))
        return SnapshotReceipt(destination, "a" * 64, 123)
    monkeypatch.setattr(schema, "snapshot_sqlite", snapshot)
    assert schema._backup(database, 4) == (str(destination), "a" * 64)
    assert calls == [(database, database.parent / "migration-backups", "Notes.sqlite3-from-v4")]


@pytest.mark.parametrize('prefix', ['pnbp_', 'pretty_notebook_'])
def test_legacy_namespace_database_is_refused_without_new_tables(tmp_path, web_storage, prefix):
    from prettynb._internal.web_state import inspect_web_state
    database = tmp_path / 'db.sqlite3'
    table = prefix + 'schema_migrations'
    with closing(sqlite3.connect(database)) as connection:
        connection.execute(f'CREATE TABLE {table} (version INTEGER)')
        connection.execute(f'INSERT INTO {table} VALUES (5)')
        connection.commit()
    with pytest.raises(ValueError, match='Legacy namespace'):
        inspect_web_state(tmp_path, allow_pending=True)
    with pytest.raises(RuntimeError, match='Legacy namespace'):
        with TestClient(create_app(db_url=f'sqlite://{database}')):
            pass
    with closing(sqlite3.connect(database)) as connection:
        assert connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [(table,)]
        assert connection.execute(f'SELECT version FROM {table}').fetchall() == [(5,)]
    assert not (tmp_path / 'migration-backups').exists()
