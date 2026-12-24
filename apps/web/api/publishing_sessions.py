"""Durable checked transfers with one explicit catalog commit."""

import asyncio
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re
from time import time
from typing import Annotated, Literal
from uuid import UUID, uuid4

from enforce_type import Length, Min
from expose_api import HTTPException

from . import catalog, public_index, publish_api
from .notebooks import image_directory, publication_store
from .publishing_api import image_digest

MAX_ITEMS = 5000
MAX_ACTIVE = 4
SESSION_TTL = 24 * 60 * 60
RECEIPT_TTL = 7 * SESSION_TTL
MAX_STAGE_BYTES = 1024**3
_STRONG_ETAG = re.compile(r'"[A-Za-z0-9:_-]{1,96}"\Z')

SESSION_SCHEMA = (
    """CREATE TABLE prettynb_publish_sessions (
        id TEXT PRIMARY KEY, notebook_id TEXT NOT NULL REFERENCES prettynb_notebooks(id),
        user_id INTEGER NOT NULL REFERENCES user(id) ON DELETE CASCADE,
        manifest_hash TEXT NOT NULL, state TEXT NOT NULL CHECK (state IN ('open', 'committed', 'aborted')),
        expires INTEGER NOT NULL, receipt TEXT
    )""",
    "CREATE INDEX prettynb_publish_session_expiry ON prettynb_publish_sessions(expires)",
    """CREATE TABLE prettynb_publish_items (
        session_id TEXT NOT NULL REFERENCES prettynb_publish_sessions(id) ON DELETE CASCADE,
        position INTEGER NOT NULL, entry TEXT NOT NULL, staged_hash TEXT, stamp TEXT,
        derivative TEXT, feature_flags TEXT, staged_bytes INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (session_id, position)
    )""",
    """CREATE TABLE prettynb_published_images (
        notebook_id TEXT NOT NULL REFERENCES prettynb_notebooks(id),
        name TEXT NOT NULL, digest TEXT NOT NULL, modified TEXT NOT NULL,
        PRIMARY KEY (notebook_id, name)
    )""",
    """CREATE TRIGGER prettynb_session_image_insert AFTER INSERT ON prettynb_published_images
        BEGIN UPDATE prettynb_public_generation SET generation=generation+1; END""",
    """CREATE TRIGGER prettynb_session_image_update AFTER UPDATE ON prettynb_published_images
        WHEN new.digest<>old.digest
        BEGIN UPDATE prettynb_public_generation SET generation=generation+1; END""",
)


def _uuid(value):
    try:
        return str(UUID(value)) == value
    except (AttributeError, TypeError, ValueError):
        return False


def _manifest_data(entries):
    return json.dumps([asdict(entry) for entry in entries], sort_keys=True, separators=(",", ":"))


@dataclass(frozen=True, slots=True, kw_only=True)
class Entry:
    kind: Literal["page", "image"]
    action: Literal["put", "check", "delete"]
    name: Annotated[str, Length(min=1, max=499)]
    etag: str | None = None
    identity: str | None = None
    revision: Annotated[int, Min(1)] | None = None
    current_hash: str | None = None
    digest: str | None = None
    source_hash: str | None = None
    renderer_fingerprint: str | None = None
    title: Annotated[str, Length(max=500)] | None = None
    aliases: Annotated[list[str], Length(max=100)] = field(default_factory=list)
    previous_name: Annotated[str, Length(min=1, max=499)] | None = None
    restore: bool = False

    def __post_init__(self):
        if self.etag is not None and not _STRONG_ETAG.fullmatch(self.etag):
            raise ValueError("Use a strong inventory ETag.")
        for digest in (self.current_hash, self.digest, self.source_hash, self.renderer_fingerprint):
            if digest is not None and not catalog.DIGEST_PATTERN.fullmatch(digest):
                raise ValueError("Use lowercase SHA-256 digests.")
        if (self.action != "put" and self.etag is None) or (self.etag is None) != (self.current_hash is None):
            raise ValueError("Supply the expected ETag and digest for an existing record.")
        if self.kind == "image":
            if (self.action == "delete" or any(value is not None for value in (
                self.identity, self.revision, self.source_hash, self.renderer_fingerprint,
                self.title, self.previous_name,
            )) or self.aliases or self.restore or self.digest is None):
                raise ValueError("Invalid image manifest entry.")
            return
        if self.etag is None:
            if self.identity is not None or self.revision is not None or self.previous_name is not None or self.restore:
                raise ValueError("A new publication cannot claim an existing identity.")
        elif not _uuid(self.identity) or self.revision is None:
            raise ValueError("An existing publication requires its remote UUID and revision.")
        if self.action == "put":
            if None in (self.digest, self.source_hash, self.renderer_fingerprint):
                raise ValueError("A staged page requires rendered, source and renderer digests.")
        elif (self.previous_name is not None or self.restore
              or any(value is not None for value in (self.source_hash, self.renderer_fingerprint, self.title))
              or self.aliases or self.digest is not None):
            raise ValueError("Only staged pages may change content, aliases or routes.")


@dataclass(frozen=True, slots=True)
class Manifest:
    id: str
    notebook_id: str
    entries: Annotated[list[Entry], Length(min=1, max=MAX_ITEMS)]

    def __post_init__(self):
        if not _uuid(self.id) or not _uuid(self.notebook_id):
            raise ValueError("Use canonical UUIDs for session and server notebook.")


@dataclass(frozen=True, slots=True)
class PageUpload:
    content: Annotated[str, Length(max=publish_api.MAX_PUBLICATION_CHARS)]


def image_object(store, name, digest):
    suffix = Path(name).suffix.lower()
    if suffix not in publish_api.ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(400, "Unsupported image type.")
    return catalog.blob_path(store.pages / ".image-blobs", digest, suffix=suffix)


async def image_records(connection, notebook_id):
    return await connection.fetch_all(
        "SELECT name, digest, modified FROM prettynb_published_images WHERE notebook_id=?", [notebook_id])


async def expire_sessions(connection, *, dry_run=False):
    selected = await connection.fetch_all(
        "SELECT id FROM prettynb_publish_sessions WHERE expires<=? ORDER BY expires LIMIT 8", [int(time())])
    if selected and not dry_run:
        await connection.execute(
            "DELETE FROM prettynb_publish_sessions WHERE id IN (SELECT value FROM json_each(?))",
            [json.dumps([row["id"] for row in selected])])
    return len(selected)


async def collect_images(store, *, dry_run):
    directory = store.pages / ".image-blobs"
    if directory.is_symlink():
        raise RuntimeError("Image object storage must be a regular directory.")
    if not directory.exists():
        return []
    rows = await store.database.fetch_all(
        """SELECT name, digest FROM prettynb_published_images
        UNION SELECT json_extract(entry, '$.name'), staged_hash FROM prettynb_publish_items
        WHERE staged_hash IS NOT NULL AND json_extract(entry, '$.kind')='image'""")
    referenced = {image_object(store, row["name"], row["digest"]).name for row in rows}
    removed = []
    for path in sorted(directory.iterdir()):
        if (path.name in referenced or path.suffix not in publish_api.ALLOWED_IMAGE_EXTENSIONS
            or not catalog.DIGEST_PATTERN.fullmatch(path.stem)):
            continue
        await asyncio.to_thread(catalog._read_blob_bytes, directory, path.stem, path.suffix)
        if not dry_run:
            path.unlink()
        removed.append(path.name)
        if len(removed) >= 200:
            break
    if removed and not dry_run:
        await asyncio.to_thread(catalog._sync_directory, directory)
    return removed


async def _lookup(connection, store, user_id, session_id, *, allow_expired=False):
    rows = await connection.fetch_all(
        "SELECT * FROM prettynb_publish_sessions WHERE id=? AND notebook_id=? AND user_id=?",
        [session_id, store.notebook_id, user_id],
    )
    if not rows or not allow_expired and rows[0]["expires"] <= int(time()):
        raise HTTPException(404, "Publishing session not found or expired.")
    return rows[0]


async def _items(connection, session_id):
    rows = await connection.fetch_all(
        "SELECT position, entry, staged_hash FROM prettynb_publish_items WHERE session_id=? ORDER BY position",
        [session_id],
    )
    return [(row["position"], Entry(**json.loads(row["entry"])), row["staged_hash"]) for row in rows]


async def _status(connection, session):
    result = {"id": session["id"], "notebook_id": session["notebook_id"], "state": session["state"],
              "manifest_hash": session["manifest_hash"], "expires": session["expires"]}
    if session["state"] == "committed":
        result["receipt"] = json.loads(session["receipt"])
    elif session["state"] == "open":
        result["pending"] = [position for position, entry, digest in await _items(connection, session["id"])
                             if entry.action == "put" and digest is None]
    return result


async def _resolve_manifest(connection, store, directory, entries):
    rows = await connection.fetch_all(
        """SELECT n.*, r.body_hash FROM prettynb_notes n
        JOIN prettynb_revisions r ON r.note_id=n.id AND r.revision=n.current_revision""")
    canonical = {row["canonical_route"]: row for row in rows}
    owner = {route: row["id"] for row in rows for route in (row["canonical_route"], *json.loads(row["aliases"]))}
    slots = {row["slot"] for row in await connection.fetch_all("SELECT slot FROM prettynb_notebooks")}
    pictures = {row["name"]: row["digest"] for row in await image_records(connection, store.notebook_id)}
    claimed, sources, resolved = set(), set(), []
    for entry in entries:
        if entry.kind == "image":
            target = publish_api.image_path(entry.name, directory)
            actual = pictures.get(entry.name)
            if actual is None and target.exists():
                actual = await asyncio.to_thread(image_digest, target)
            expected = f'"sha256-{actual}"' if actual is not None else None
            if entry.etag != expected or entry.current_hash != actual or entry.action == "check" and entry.digest != actual:
                raise HTTPException(412, "An image changed after manifest review.")
            key = ("image", entry.name)
            if key in claimed:
                raise HTTPException(409, "The manifest repeats an image name.")
            claimed.add(key)
            resolved.append((None, ()))
            continue
        names = {"/" + entry.name, *entry.aliases}
        prior = "/" + (entry.previous_name or entry.name)
        for route in names | {prior}:
            try:
                catalog.validate_route(route, allow_namespace=True)
            except ValueError as error:
                raise HTTPException(400, "Invalid publication route in the manifest.") from error
            parts = route.split("/")
            if (store.slug != "default" and not route.startswith("/n/" + store.slug + "/")
                or store.slug == "default" and parts[1] == "n" and len(parts) > 2 and parts[2] in slots):
                raise HTTPException(409, "A manifest route is outside the selected notebook.")
        note = canonical.get(prior)
        if note is not None and note["notebook_id"] != store.notebook_id:
            raise HTTPException(409, "A manifest route belongs to another notebook.")
        if note is None:
            if entry.etag is not None:
                raise HTTPException(412, "A publication disappeared after manifest review.")
        else:
            etag = catalog.state_etag(note) if entry.restore else catalog.publication_etag(note)
            if ((entry.identity, entry.revision, entry.etag, entry.current_hash) !=
                    (note["id"], note["current_revision"], etag, note["body_hash"])):
                raise HTTPException(412, "A publication changed after manifest review.")
            if note["id"] in sources:
                raise HTTPException(409, "The manifest repeats a publication identity.")
            sources.add(note["id"])
            names.update(json.loads(note["aliases"]))
            if entry.previous_name is not None:
                names.add(prior)
        for route in names:
            other = owner.get(route)
            key = ("page", route)
            if key in claimed or other is not None and (note is None or other != note["id"]):
                raise HTTPException(409, "A manifest route or alias is already claimed.")
            if other is None and catalog.SLUG_PATTERN.fullmatch(route[1:]):
                legacy_path = store.pages / (route[1:] + ".html")
                if (legacy_path.exists() or legacy_path.is_symlink()) and await store._unclaimed_legacy(route[1:], connection=connection):
                    raise HTTPException(409, "Import uncataloged legacy pages before claiming their routes.")
            claimed.add(key)
        resolved.append((note, sorted(names - {"/" + entry.name})))
    return resolved


async def begin(request, user_id, manifest):
    store = await publication_store(request)
    if store.notebook_id != manifest.notebook_id:
        raise HTTPException(409, "The manifest belongs to a different server notebook.")
    directory = await image_directory(request)
    payload = _manifest_data(manifest.entries)
    fingerprint = hashlib.sha256(payload.encode()).hexdigest()
    now = int(time())
    async with store.lock:
        database = store.database
        await expire_sessions(database)
        existing = await database.fetch_all("SELECT * FROM prettynb_publish_sessions WHERE id=?", [manifest.id])
        if existing:
            session = await _lookup(database, store, user_id, manifest.id)
            if fingerprint != session["manifest_hash"]:
                raise HTTPException(409, "This session ID is bound to a different manifest.")
            return await _status(database, session)
        active, = await database.fetch_all("SELECT count(*) AS total FROM prettynb_publish_sessions WHERE state='open' AND expires>?", [now])
        if active["total"] >= MAX_ACTIVE:
            raise HTTPException(409, "Too many open publishing sessions. Finish or abort one and retry.")
        await _resolve_manifest(database, store, directory, manifest.entries)
        async with database.transaction() as transaction:
            await transaction.execute(
                "INSERT INTO prettynb_publish_sessions VALUES (?, ?, ?, ?, 'open', ?, NULL)",
                [manifest.id, store.notebook_id, user_id, fingerprint, now + SESSION_TTL])
            await transaction.execute(
                """INSERT INTO prettynb_publish_items (session_id, position, entry)
                SELECT ?, key, value FROM json_each(?)""", [manifest.id, payload])
        return await _status(database, await _lookup(database, store, user_id, manifest.id))


async def status(request, user_id, session_id):
    store = await publication_store(request)
    # Read the session and its pending entries from the same writer-ordered state.
    async with store.lock:
        return await _status(store.database, await _lookup(store.database, store, user_id, session_id))


async def abort(request, user_id, session_id):
    store = await publication_store(request)
    async with store.lock:
        session = await _lookup(store.database, store, user_id, session_id)
        if session["state"] == "committed":
            raise HTTPException(409, "A committed publishing session cannot be aborted.")
        if session["state"] == "open":
            async with store.database.transaction() as transaction:
                await transaction.execute("DELETE FROM prettynb_publish_items WHERE session_id=?", [session_id])
                await transaction.execute(
                    "UPDATE prettynb_publish_sessions SET state='aborted', expires=? WHERE id=?",
                    [int(time()) + RECEIPT_TTL, session_id])
        return await _status(store.database, await _lookup(store.database, store, user_id, session_id))


async def stage(request, user_id, session_id, position, kind, content, *, filename=None):
    store = await publication_store(request)
    session = await _lookup(store.database, store, user_id, session_id)
    if session["state"] != "open":
        raise HTTPException(409, "The publishing session is no longer open.")
    rows = await store.database.fetch_all(
        "SELECT entry, staged_hash FROM prettynb_publish_items WHERE session_id=? AND position=?",
        [session_id, position])
    if not rows:
        raise HTTPException(404, "No such manifest entry.")
    entry = Entry(**json.loads(rows[0]["entry"]))
    if entry.kind != kind or entry.action != "put" or filename is not None and filename != entry.name:
        raise HTTPException(409, "The upload does not match the reviewed manifest entry.")
    data = content.encode() if kind == "page" else content
    digest = hashlib.sha256(data).hexdigest()
    if digest != entry.digest:
        raise HTTPException(400, "The upload digest does not match the reviewed manifest.")
    if rows[0]["staged_hash"] == digest:
        return {"position": position, "digest": digest}
    derivative = flags = stamp = None
    if kind == "page":
        derivative = await asyncio.to_thread(public_index.prepare_derivative, content)
        flags = json.dumps(await asyncio.to_thread(catalog.feature_flags, content))
    async with store.lock:
        session = await _lookup(store.database, store, user_id, session_id)
        if session["state"] != "open":
            raise HTTPException(409, "The publishing session is no longer open.")
        usage, = await store.database.fetch_all(
            """SELECT coalesce(sum(staged_bytes), 0) AS bytes FROM prettynb_publish_items
            WHERE session_id=? AND position<>?""", [session_id, position])
        if usage["bytes"] + len(data) > MAX_STAGE_BYTES:
            raise HTTPException(413, "This session exceeds the 1 GiB staged content limit.")
        if kind == "page":
            await asyncio.to_thread(catalog._write_blob, store.blobs, content)
            stamp = json.dumps(await asyncio.to_thread(public_index._blob_stamp, store, digest))
        else:
            target = image_object(store, entry.name, digest)
            await asyncio.to_thread(catalog._write_blob_bytes, target.parent, data, target.suffix)
        async with store.database.transaction() as transaction:
            await transaction.execute(
                """UPDATE prettynb_publish_items SET staged_hash=?, stamp=?, derivative=?, feature_flags=?,
                staged_bytes=? WHERE session_id=? AND position=?""",
                [digest, stamp, derivative, flags, len(data), session_id, position])
            await transaction.execute("UPDATE prettynb_publish_sessions SET expires=? WHERE id=?",
                                      [int(time()) + SESSION_TTL, session_id])
    return {"position": position, "digest": digest}


async def _apply_page(transaction, entry, note, aliases, staged, now, notebook_id):
    if entry.action == "delete":
        await transaction.execute("UPDATE prettynb_notes SET visibility='deleted' WHERE id=?", [note["id"]])
        return {"id": note["id"], "revision": note["current_revision"], "deleted": True}
    if entry.action == "check":
        return {"id": note["id"], "revision": note["current_revision"], "etag": entry.etag}
    identity, revision = (note["id"], note["current_revision"] + 1) if note else (str(uuid4()), 1)
    route = "/" + entry.name
    title = entry.name if entry.title is None else entry.title
    row = {"id": identity, "current_revision": revision, "canonical_route": route, "title": title,
           "aliases": json.dumps(aliases), "visibility": "public"}
    if note:
        await transaction.execute(
            """UPDATE prettynb_notes SET canonical_route=?, title=?, aliases=?, current_revision=?,
            visibility='public' WHERE id=?""", [route, title, row["aliases"], revision, identity])
    else:
        await transaction.execute(
            """INSERT INTO prettynb_notes (id, notebook_id, canonical_route, title, aliases, visibility, current_revision)
            VALUES (?, ?, ?, ?, ?, 'public', ?)""", [identity, notebook_id, route, title, row["aliases"], revision])
    await transaction.execute(
        """INSERT INTO prettynb_revisions VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [identity, revision, entry.digest, entry.source_hash, entry.digest, entry.renderer_fingerprint,
         staged["feature_flags"], now])
    await public_index.save_derivative(transaction, identity, entry.digest, json.loads(staged["stamp"]), staged["derivative"])
    return {"id": identity, "revision": revision, "etag": catalog.publication_etag(row)}


async def commit(request, user_id, session_id):
    store = await publication_store(request)
    directory = await image_directory(request)
    async with store.lock:
        database = store.database
        session = await _lookup(database, store, user_id, session_id)
        if session["state"] == "committed":
            return await _status(database, session)
        if session["state"] != "open":
            raise HTTPException(409, "The publishing session is no longer open.")
        items = await _items(database, session_id)
        entries = [entry for _, entry, _ in items]
        if ([position for position, _, _ in items] != list(range(len(entries)))
            or hashlib.sha256(_manifest_data(entries).encode()).hexdigest() != session["manifest_hash"]):
            raise HTTPException(409, "The stored manifest is incomplete or inconsistent.")
        if any(entry.action == "put" and staged != entry.digest for _, entry, staged in items):
            raise HTTPException(409, "The reviewed manifest is incomplete.")
        resolved = await _resolve_manifest(database, store, directory, entries)
        # The shared writer lock coordinates checked writes and orphan collection.
        # Verify staged byte objects before opening the final SQLite transaction.
        def verify():
            for _, entry, _ in items:
                if entry.action != "put":
                    continue
                if entry.kind == "page":
                    catalog._read_blob(store.blobs, entry.digest)
                else:
                    target = image_object(store, entry.name, entry.digest)
                    catalog._read_blob_bytes(target.parent, entry.digest, target.suffix)
        await asyncio.to_thread(verify)
        now = datetime.now(UTC).isoformat()
        receipts = []
        async with database.transaction() as transaction:
            for (position, entry, _), (note, aliases) in zip(items, resolved, strict=True):
                if entry.kind == "page":
                    staged = None
                    if entry.action == "put":
                        staged, = await transaction.fetch_all(
                            """SELECT stamp, derivative, feature_flags FROM prettynb_publish_items
                            WHERE session_id=? AND position=?""", [session_id, position])
                    result = await _apply_page(transaction, entry, note, aliases, staged, now, store.notebook_id)
                else:
                    if entry.action == "put":
                        await transaction.execute(
                            """INSERT INTO prettynb_published_images VALUES (?, ?, ?, ?)
                            ON CONFLICT(notebook_id, name) DO UPDATE SET digest=excluded.digest, modified=excluded.modified""",
                            [store.notebook_id, entry.name, entry.digest, now])
                    result = {"etag": f'"sha256-{entry.digest}"'}
                receipts.append({"position": position, "kind": entry.kind, "name": entry.name,
                                 "digest": entry.digest, **result})
            public, = await transaction.fetch_all("SELECT count(*) AS total FROM prettynb_notes WHERE visibility='public'")
            if public["total"] > public_index.MAX_DOCUMENTS:
                raise HTTPException(409, "The manifest would exceed the public catalog capacity.")
            generation, = await transaction.fetch_all("SELECT generation FROM prettynb_public_generation WHERE slot=1")
            receipt = json.dumps({"generation": generation["generation"], "entries": receipts})
            await transaction.execute("DELETE FROM prettynb_publish_items WHERE session_id=?", [session_id])
            await transaction.execute(
                """UPDATE prettynb_publish_sessions SET state='committed', receipt=?, expires=? WHERE id=?""",
                [receipt, int(time()) + RECEIPT_TTL, session_id])
        return await _status(database, await _lookup(database, store, user_id, session_id))
