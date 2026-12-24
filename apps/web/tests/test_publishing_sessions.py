from contextlib import closing
from hashlib import sha256
import sqlite3
from uuid import uuid4

from starlette.testclient import TestClient

from prettynb_web.main import create_app
from prettynb_web.api import catalog, schema

ENDPOINT = "/api/publishing/sessions"


def digest(text):
    return sha256(text.encode()).hexdigest()


def put(name, content, existing=None, **changes):
    result = {"kind": "page", "action": "put", "name": name, "digest": digest(content),
              "source_hash": digest(content), "renderer_fingerprint": digest("renderer")}
    if existing:
        result.update(identity=existing["id"], revision=existing["revision"],
                      etag=existing["etag"], current_hash=existing["rendered_hash"])
    return {**result, **changes}


def start(client, auth, entries):
    notebook = client.get("/api/publishing/catalog", headers=auth).json()["notebook_id"]
    result = client.post(ENDPOINT, headers=auth, json={"id": str(uuid4()), "notebook_id": notebook, "entries": entries})
    assert result.status_code == 200, result.text
    return f"{ENDPOINT}/{result.json()['id']}"


def stage(client, auth, session, position, body):
    return client.put(f"{session}/pages/{position}", headers=auth, json={"content": body})


def test_session_conflict_rolls_back_moves_and_prunes(client, auth_headers):
    auth = auth_headers
    for name in ("old/one", "old/prune"):
        assert client.post("/api/publishment", headers=auth, json={"name": name, "content": "Old text"}).status_code == 201
    catalog = client.get("/api/publishing/catalog", headers=auth).json()
    source, prune = catalog["pages"]
    requested = "First revision of the moved page"
    move = put("new/nested/one", requested, source, previous_name="old/one", aliases=["/additional/one"])
    delete = {"kind": "page", "action": "delete", "name": "old/prune", "identity": prune["id"],
              "revision": prune["revision"], "etag": prune["etag"], "current_hash": prune["rendered_hash"]}
    session = start(client, auth, [move, delete])
    assert client.post(session + "/commit", headers=auth).status_code == 409
    assert stage(client, auth, session, 0, "wrong").status_code == 400
    assert stage(client, auth, session, 0, requested).status_code == 200
    assert stage(client, auth, session, 0, requested).status_code == 200
    assert client.get("/new/nested/one").status_code == 404
    assert client.get("/old/one").status_code == 200
    assert client.post("/api/publishment", headers=auth, json={"name": "old/prune", "content": "Concurrent edit"}).status_code == 201
    assert client.post(session + "/commit", headers=auth).status_code == 412
    assert client.get("/old/one").status_code == 200
    assert "Concurrent edit" in client.get("/old/prune").text
    assert client.delete(session, headers=auth).json()["state"] == "aborted"
    assert client.post(session + "/commit", headers=auth).status_code == 409

    current = client.get("/api/publishing/catalog", headers=auth).json()["pages"][1]
    delete.update(etag=current["etag"], revision=current["revision"], current_hash=current["rendered_hash"])
    session = start(client, auth, [move, delete])
    assert stage(client, auth, session, 0, requested).status_code == 200
    response = client.post(session + "/commit", headers=auth)
    assert response.status_code == 200, response.text
    assert client.get("/old/one", follow_redirects=False).headers["location"] == "/new/nested/one"
    assert client.get("/additional/one", follow_redirects=False).headers["location"] == "/new/nested/one"
    assert client.get("/old/prune").status_code == 404
    assert client.get("/api/search", params={"q": "Old text"}).json()["total"] == 0
    assert client.get("/api/search", params={"q": requested}).json()["total"] == 1


def test_staging_survives_restart_and_commits_one_shared_generation(web_storage, tmp_path, root_credentials, bootstrap_headers):
    db = tmp_path / "session.sqlite3"
    with TestClient(create_app(db_url=f"sqlite://{db}")) as writer:
        assert writer.post("/api/users", json=root_credentials, headers=bootstrap_headers).status_code == 200
        token = writer.post("/api/token", data={"username": root_credentials["username"],
                            "password": root_credentials["password_hash"]}).json()["access_token"]
        auth = {"Authorization": "Bearer " + token}
        session = start(writer, auth, [put("guides/a", "Alpha public"), put("guides/b", "Beta public")])
        assert stage(writer, auth, session, 0, "Alpha public").status_code == 200
        assert writer.get("/api/search", params={"q": "public"}).json()["total"] == 0
    with (TestClient(create_app(db_url=f"sqlite://{db}")) as writer,
          TestClient(create_app(db_url=f"sqlite://{db}")) as reader):
        assert writer.get(session, headers=auth).json()["pending"] == [1]
        assert stage(writer, auth, session, 1, "Beta public").status_code == 200
        assert reader.get("/api/search", params={"q": "public"}).json()["total"] == 0
        assert writer.post(session + "/commit").status_code == 401
        first = writer.post(session + "/commit", headers=auth)
        assert first.status_code == 200, first.text
        assert writer.post(session + "/commit", headers=auth).json() == first.json()
        assert reader.get("/api/search", params={"q": "public"}).json()["total"] == 2


def test_schema_six_upgrade_keeps_existing_remote_identity_and_rollback_snapshot(web_storage, tmp_path):
    database = tmp_path / "legacy.sqlite3"
    identity, notebook_id = str(uuid4()), str(uuid4())
    original = catalog._write_blob(web_storage.pages / ".blobs", "Legacy retained body")
    with closing(sqlite3.connect(database)) as connection:
        connection.execute(schema.HISTORY_SCHEMA)
        for number in range(1, 7):
            name, statements = schema.MIGRATIONS[number]
            for statement in statements:
                connection.execute(statement)
            connection.execute("INSERT INTO prettynb_schema_migrations VALUES (?, ?, 'fixture', NULL, NULL)",
                               [number, name])
        connection.execute("INSERT INTO prettynb_notebooks (slot,id) VALUES ('default',?)", [notebook_id])
        connection.execute("INSERT INTO prettynb_notes VALUES (?,?,'/retained','[]','Title','public',1)",
                           [identity, notebook_id])
        connection.execute("INSERT INTO prettynb_revisions VALUES (?,1,?,NULL,?,NULL,'[]','fixture')",
                           [identity, original, original])
        connection.commit()
    with TestClient(create_app(db_url=f"sqlite://{database}")) as client:
        assert client.get("/api/search", params={"q": "Legacy retained body"}).json()["total"] == 1
        assert client.get("/retained").status_code == 200
        backup = client.app.state.schema_migration["backup_path"]
    with closing(sqlite3.connect(backup)) as connection:
        assert connection.execute("SELECT max(version) FROM prettynb_schema_migrations").fetchone() == (6,)
        assert connection.execute("SELECT id,notebook_id,current_revision FROM prettynb_notes").fetchone() == (
            identity, notebook_id, 1)
    assert catalog._read_blob(web_storage.pages / ".blobs", original) == "Legacy retained body"
