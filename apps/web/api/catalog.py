"""Single-notebook publication revisions and immutable rendered bodies."""

import asyncio
import hashlib
import json
import os
import re
import tempfile
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from uuid import uuid4
from prettynb._internal.routes import SEGMENT, validate_route


SLUG_PATTERN = SEGMENT
DIGEST_PATTERN = re.compile(r"[a-f0-9]{64}\Z")
LEGACY_PAGE_PREFIX = "{% extends 'shared/layout.html' %}\n\n{% block content %}\n\n"
LEGACY_PAGE_SUFFIX = "\n\n{% endblock %}"
CATALOG_SCHEMA = (
    """CREATE TABLE prettynb_notebooks (
        slot TEXT PRIMARY KEY CHECK (slot = 'default'),
        id TEXT NOT NULL UNIQUE
    )""",
    """CREATE TABLE prettynb_notes (
        id TEXT PRIMARY KEY,
        notebook_id TEXT NOT NULL REFERENCES prettynb_notebooks(id),
        canonical_route TEXT NOT NULL UNIQUE,
        aliases TEXT NOT NULL DEFAULT '[]',
        title TEXT NOT NULL,
        visibility TEXT NOT NULL CHECK (visibility IN ('public', 'deleted')),
        current_revision INTEGER NOT NULL CHECK (current_revision >= 1),
        FOREIGN KEY (id, current_revision) REFERENCES prettynb_revisions(note_id, revision)
            DEFERRABLE INITIALLY DEFERRED
    )""",
    """CREATE TABLE prettynb_revisions (
        note_id TEXT NOT NULL REFERENCES prettynb_notes(id),
        revision INTEGER NOT NULL CHECK (revision >= 1),
        body_hash TEXT NOT NULL,
        source_hash TEXT,
        rendered_hash TEXT NOT NULL,
        renderer_fingerprint TEXT,
        feature_flags TEXT NOT NULL,
        published_at TEXT NOT NULL,
        PRIMARY KEY (note_id, revision)
    )""",
)
RELEASED_ROUTES_SCHEMA = (
    """CREATE TABLE prettynb_released_routes (
        route TEXT NOT NULL,
        note_id TEXT NOT NULL REFERENCES prettynb_notes(id),
        PRIMARY KEY (route, note_id)
    )""",
)
_SELECT_CURRENT = object()


class RouteConflict(ValueError):
    """A route or alias already belongs to a different publication."""


class RevisionConflict(ValueError):
    """A checked write no longer matches the current representation."""


def state_etag(note):
    """Bind lifecycle operations to a head, route ownership and visibility."""
    if note is None:
        return None
    values = [note[key] for key in ("id", "current_revision", "canonical_route", "title", "aliases", "visibility")]
    digest = hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()
    return f'"state-{digest}"'


def publication_etag(note):
    if note is None or note["visibility"] != "public":
        return None
    values = [note[key] for key in ("id", "current_revision", "canonical_route", "title", "aliases")]
    digest = hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()
    return f'"{digest}"'


def check_revision(note, expected_etag, *, legacy_exists=False):
    current = publication_etag(note)
    if expected_etag == "*":
        if current is not None or legacy_exists:
            raise RevisionConflict("Publication already exists; refresh the inventory.")
    elif current is None or current != expected_etag:
        raise RevisionConflict("Publication changed; refresh the inventory before retrying.")


def publication_body(content):
    """Unwrap known legacy envelopes without evaluating any template syntax."""
    for newline in ("\n", "\r\n", "\r"):
        prefix = LEGACY_PAGE_PREFIX.replace("\n", newline)
        suffix = LEGACY_PAGE_SUFFIX.replace("\n", newline)
        if content.startswith(prefix) and content.endswith(suffix):
            return content[len(prefix):-len(suffix)]
    return content


class _Features(HTMLParser):
    def __init__(self):
        super().__init__()
        self.flags = set()

    def handle_starttag(self, tag, attrs):
        if tag in {"pre", "code"}:
            self.flags.add("code")
        if tag == "table":
            self.flags.add("table")
        classes = (dict(attrs).get("class") or "").split()
        if "mermaid" in classes or tag == "code" and "language-mermaid" in classes:
            self.flags.add("mermaid")


def feature_flags(body):
    parser = _Features()
    parser.feed(body)
    return sorted(parser.flags)


def _sync_directory(path):
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def blob_path(directory, digest, *, suffix=".html"):
    if not isinstance(digest, str) or not DIGEST_PATTERN.fullmatch(digest):
        raise RuntimeError("Invalid publication blob hash; preserve state and restore a verified backup.")
    if directory.is_symlink() or directory.parent.is_symlink():
        raise RuntimeError("Publication storage must not use symlink directories.")
    return directory / f"{digest}{suffix}"


def _read_blob(directory, digest):
    return _read_blob_bytes(directory, digest).decode("utf-8")


def _read_blob_bytes(directory, digest, suffix=".html"):
    path = blob_path(directory, digest, suffix=suffix)
    if path.is_symlink():
        raise RuntimeError("Publication blobs must be regular files.")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise RuntimeError("Publication blob checksum mismatch; restore a verified backup.")
    return data


def _write_blob(directory, body):
    return _write_blob_bytes(directory, body.encode("utf-8"))


def _write_blob_bytes(directory, data, suffix=".html"):
    digest = hashlib.sha256(data).hexdigest()
    target = blob_path(directory, digest, suffix=suffix)
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    _sync_directory(directory.parent)
    if target.exists() or target.is_symlink():
        _read_blob_bytes(directory, digest, suffix)
        return digest
    descriptor, name = tempfile.mkstemp(prefix=".body-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(name, target)
        except FileExistsError:
            _read_blob_bytes(directory, digest, suffix)
        _sync_directory(directory)
    finally:
        Path(name).unlink(missing_ok=True)
    return digest


class PublicationStore:
    """Coordinated mutations; SQLite and immutable blobs are authority."""

    def __init__(self, pages, database, *, lock=None):
        self.pages = Path(pages)
        self.database = database
        self.blobs = self.pages / ".blobs"
        self.lock = lock if lock is not None else asyncio.Lock()
        self.notebook_id = None

    async def start(self):
        async with self.lock:
            async with self.database.transaction() as transaction:
                await transaction.execute("INSERT OR IGNORE INTO prettynb_notebooks (slot, id) VALUES ('default', ?)", [str(uuid4())])
                rows = await transaction.fetch_all("SELECT id FROM prettynb_notebooks WHERE slot='default'")
                self.notebook_id = rows[0]["id"]
            await self._import_legacy()

    async def _note(self, name, *, connection=None):
        connection = connection or self.database
        rows = await connection.fetch_all("SELECT * FROM prettynb_notes WHERE canonical_route=?", ["/" + name])
        return rows[0] if rows else None

    def _legacy(self, name):
        if not SLUG_PATTERN.fullmatch(name):
            return None
        path = self.pages / f"{name}.html"
        if path.is_symlink():
            raise RuntimeError("Legacy publications must be regular files.")
        if not path.is_file():
            return None
        before = path.stat()
        with path.open(encoding="utf-8", newline="") as stream:
            body = publication_body(stream.read())
        after = path.stat()
        if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
            raise RuntimeError("Legacy publication changed during import; retry from stopped stable state.")
        return body, datetime.fromtimestamp(before.st_mtime, UTC).isoformat()

    async def _unclaimed_legacy(self, name, *, connection=None):
        if not SLUG_PATTERN.fullmatch(name):
            return None
        path = self.pages / f"{name}.html"
        if not path.is_file() and not path.is_symlink():
            return None
        connection = connection or self.database
        released = await connection.fetch_all(
            "SELECT 1 FROM prettynb_released_routes WHERE route=? LIMIT 1", ["/" + name])
        return None if released else self._legacy(name)

    async def _released_routes(self):
        rows = await self.database.fetch_all(
            "SELECT DISTINCT route FROM prettynb_released_routes")
        return {row["route"] for row in rows}

    async def _revision(self, transaction, note_id, revision, digest, body, published_at):
        await transaction.execute(
            "INSERT INTO prettynb_revisions (note_id, revision, body_hash, source_hash, rendered_hash, renderer_fingerprint, feature_flags, published_at) VALUES (?, ?, ?, NULL, ?, NULL, ?, ?)",
            [note_id, revision, digest, digest, json.dumps(feature_flags(body)), published_at],
        )

    async def _create(self, transaction, name, bodies, *, visibility="public"):
        note_id = str(uuid4())
        await transaction.execute(
            "INSERT INTO prettynb_notes (id, notebook_id, canonical_route, title, visibility, current_revision) VALUES (?, ?, ?, ?, ?, ?)",
            [note_id, self.notebook_id, "/" + name, name, visibility, len(bodies)],
        )
        for revision, (digest, body, stamp) in enumerate(bodies, start=1):
            await self._revision(transaction, note_id, revision, digest, body, stamp)
        return note_id

    async def _import_legacy(self):
        rows = await self.database.fetch_all("SELECT canonical_route, aliases FROM prettynb_notes")
        known = await self._released_routes()
        known.update(route for row in rows for route in (row["canonical_route"], *json.loads(row["aliases"])))
        imports = []
        for path in sorted(self.pages.iterdir()):
            if path.is_file() and path.suffix == ".html" and SLUG_PATTERN.fullmatch(path.stem) and "/" + path.stem not in known:
                body, stamp = self._legacy(path.stem)
                digest = await asyncio.to_thread(_write_blob, self.blobs, body)
                imports.append((path.stem, digest, body, stamp))
        if imports:
            for name, _, body, stamp in imports:
                if self._legacy(name) != (body, stamp):
                    raise RuntimeError("Legacy pages changed before catalog import; retry from stopped stable state.")
            async with self.database.transaction() as transaction:
                for name, digest, body, stamp in imports:
                    await self._create(transaction, name, [(digest, body, stamp)])

    async def _claim(self, name, aliases=(), previous_name=None, *, allow_deleted_previous=False, connection=None):
        connection = connection or self.database
        route = validate_route("/" + name, allow_namespace=True)
        note = await self._note(name, connection=connection)
        if previous_name is not None:
            validate_route("/" + previous_name, allow_namespace=True)
            previous = await self._note(previous_name, connection=connection)
            if previous is None or (previous["visibility"] != "public" and not allow_deleted_previous):
                raise RouteConflict("The previous canonical publication does not exist.")
            if note and note["id"] != previous["id"]:
                raise RouteConflict("The destination route already belongs to another publication.")
            note = previous
        claimed = set(aliases)
        for alias in claimed:
            validate_route(alias, allow_namespace=True)
        if note:
            claimed.update(json.loads(note["aliases"]))
            if note["canonical_route"] != route:
                claimed.add(note["canonical_route"])
        claimed.discard(route)
        rows = await connection.fetch_all("SELECT id, canonical_route, aliases, visibility FROM prettynb_notes")
        known = set()
        for row in rows:
            owned = {row["canonical_route"], *json.loads(row["aliases"])}
            known.update(owned)
            if (not note or row["id"] != note["id"]) and owned & {route, *claimed}:
                collision = sorted(owned & {route, *claimed})[0]
                raise RouteConflict(f"Route or alias {collision!r} belongs to {row['canonical_route']!r} (identity {row['id']}, {row['visibility']}).")
        for candidate in {route, *claimed} - known:
            if await self._unclaimed_legacy(candidate[1:], connection=connection) is not None:
                # Ordinary legacy updates may import their existing original.
                if candidate != route or previous_name is not None:
                    raise RouteConflict("A route or alias collides with an uncataloged legacy page.")
        return note, sorted(claimed)

    async def preview_routes(self, claims):
        async with self.lock:
            conflicts, seen, sources = [], {}, set()
            for claim in claims:
                try:
                    note, aliases = await self._claim(claim["name"], claim.get("aliases", ()), claim.get("previous_name"), allow_deleted_previous=True)
                    identity = note["id"] if note else "/" + claim["name"]
                    if identity in sources:
                        raise RouteConflict("The same publication appears more than once in the route plan.")
                    sources.add(identity)
                    for route in ("/" + claim["name"], *aliases):
                        if route in seen:
                            raise RouteConflict("Two planned publications claim the same route or alias.")
                        seen[route] = identity
                except (ValueError, RouteConflict) as error:
                    conflicts.append({"name": claim["name"], "detail": str(error)})
            return {"valid": not conflicts, "conflicts": conflicts, "dry_run": True}

    async def catalog_inventory(self):
        rows = await self.database.fetch_all(
            """SELECT n.*, r.rendered_hash FROM prettynb_notes n JOIN prettynb_revisions r
            ON n.id=r.note_id AND n.current_revision=r.revision
            WHERE n.canonical_route LIKE '/%' ORDER BY n.canonical_route""")
        return [{"pub_name": row["canonical_route"][1:] + ".html", "id": row["id"],
                 "notebook_id": row["notebook_id"], "state": row["visibility"],
                 "revision": row["current_revision"], "title": row["title"],
                 "aliases": json.loads(row["aliases"]), "rendered_hash": row["rendered_hash"],
                 "state_etag": state_etag(row), "etag": publication_etag(row)} for row in rows]

    async def move(self, previous_name, name, *, expected_state, restore=False):
        """Explicitly move an owned identity, including a retained tombstone."""
        if type(restore) is not bool:
            raise ValueError("restore must be boolean.")
        async with self.lock:
            async with self.database.transaction() as transaction:
                source = await self._note(previous_name, connection=transaction)
                if source is None or state_etag(source) != expected_state:
                    raise RevisionConflict("Publication state changed; refresh the catalog before moving.")
                note, aliases = await self._claim(name, previous_name=previous_name,
                    allow_deleted_previous=True, connection=transaction)
                head, = await transaction.fetch_all(
                    "SELECT * FROM prettynb_revisions WHERE note_id=? AND revision=?",
                    [source["id"], source["current_revision"]])
                body = await asyncio.to_thread(_read_blob, self.blobs, head["body_hash"])
                revision = source["current_revision"] + 1
                await self._revision(transaction, source["id"], revision, head["body_hash"], body, datetime.now(UTC).isoformat())
                await transaction.execute(
                    "UPDATE prettynb_revisions SET source_hash=?, renderer_fingerprint=? WHERE note_id=? AND revision=?",
                    [head["source_hash"], head["renderer_fingerprint"], source["id"], revision])
                visibility = "public" if restore else source["visibility"]
                await transaction.execute(
                    "UPDATE prettynb_notes SET canonical_route=?, aliases=?, current_revision=?, visibility=? WHERE id=?",
                    ["/" + name, json.dumps(aliases), revision, visibility, source["id"]])
                return await self._note(name, connection=transaction)

    async def publish(self, name, body, *, title=None, aliases=(), previous_name=None,
                      checked=False, expected_etag=None, source_hash=None, renderer_fingerprint=None):
        from .public_index import prepare_derivative

        derivative = await asyncio.to_thread(prepare_derivative, body)
        async with self.lock:
            note, claimed = await self._claim(name, aliases, previous_name)
            original = await self._unclaimed_legacy(name) if note is None else None
            if checked:
                check_revision(note, expected_etag, legacy_exists=original is not None)
            bodies = []
            if original:
                old_body, old_stamp = original
                old_hash = await asyncio.to_thread(_write_blob, self.blobs, old_body)
                bodies.append((old_hash, old_body, old_stamp))
            digest = await asyncio.to_thread(_write_blob, self.blobs, body)
            bodies.append((digest, body, datetime.now(UTC).isoformat()))
            if checked:
                return await self._commit_publication(
                    name, note, bodies, title=title, aliases=claimed,
                    checked=True, expected_etag=expected_etag,
                    source_hash=source_hash, renderer_fingerprint=renderer_fingerprint, derivative=derivative,
                )
            if title is None and not claimed and previous_name is None:
                await self._commit_publication(name, note, bodies, derivative=derivative)
            else:
                await self._commit_publication(name, note, bodies, title=title, aliases=claimed, derivative=derivative)

    async def _commit_publication(self, name, note, bodies, *, title=None, aliases=None,
                                  checked=False, expected_etag=None, source_hash=None, renderer_fingerprint=None,
                                  derivative=None):
        from .public_index import _blob_stamp, save_derivative

        digest = bodies[-1][0]
        stamp = await asyncio.to_thread(_blob_stamp, self, digest) if derivative is not None else None
        async with self.database.transaction() as transaction:
            if checked:
                current_name = note["canonical_route"][1:] if note else name
                current = await self._note(current_name, connection=transaction)
                legacy = await self._unclaimed_legacy(name, connection=transaction) if current is None else None
                check_revision(current, expected_etag, legacy_exists=legacy is not None)
                note = current
            if note is None:
                note_id = await self._create(transaction, name, bodies)
            else:
                note_id = note["id"]
                revision = note["current_revision"] + 1
                digest, body, stamp = bodies[-1]
                await self._revision(transaction, note["id"], revision, digest, body, stamp)
                await transaction.execute("UPDATE prettynb_notes SET current_revision=?, visibility='public' WHERE id=?", [revision, note["id"]])
            if title is not None or aliases is not None:
                await transaction.execute(
                    "UPDATE prettynb_notes SET canonical_route=?, title=?, aliases=? WHERE id=?",
                    ["/" + name, title if title is not None else note["title"] if note else name, json.dumps(aliases or []), note_id],
                )
            if checked:
                await transaction.execute(
                    "UPDATE prettynb_revisions SET source_hash=?, renderer_fingerprint=? WHERE note_id=? AND revision=(SELECT current_revision FROM prettynb_notes WHERE id=?)",
                    [source_hash, renderer_fingerprint, note_id, note_id],
                )
            if derivative is not None:
                await save_derivative(transaction, note_id, digest, stamp, derivative)
            return await self._note(name, connection=transaction)

    async def resolve(self, name, *, include_deleted=False):
        validate_route("/" + name, allow_namespace=True)
        rows = await self.database.fetch_all(
            "SELECT * FROM prettynb_notes WHERE canonical_route=? OR EXISTS (SELECT 1 FROM json_each(aliases) WHERE value=?)",
            ["/" + name, "/" + name],
        )
        if len(rows) > 1:
            raise RuntimeError("Ambiguous catalog route; preserve state and repair the catalog.")
        return rows[0] if rows and (include_deleted or rows[0]["visibility"] == "public") else None

    async def read(self, name):
        page = await self.read_page(name)
        return page["body"] if page else None

    async def read_page(self, name, *, selected=_SELECT_CURRENT):
        """Read body and feature metadata from the same immutable revision."""
        note = await self._note(name) if selected is _SELECT_CURRENT else selected
        if note is None:
            legacy = await self._unclaimed_legacy(name)
            return {"body": legacy[0], "feature_flags": [], "legacy": True} if legacy else None
        if note["visibility"] != "public":
            return None
        rows = await self.database.fetch_all("SELECT body_hash, feature_flags, source_hash, renderer_fingerprint FROM prettynb_revisions WHERE note_id=? AND revision=?", [note["id"], note["current_revision"]])
        if not rows:
            raise RuntimeError("Publication head has no revision; restore a verified backup.")
        row = rows[0]
        return {"body": await asyncio.to_thread(_read_blob, self.blobs, row["body_hash"]),
                "feature_flags": json.loads(row["feature_flags"]),
                "legacy": row["source_hash"] is None or row["renderer_fingerprint"] is None}

    async def inventory(self, *, detailed=False):
        rows = await self.database.fetch_all("SELECT n.*, r.source_hash, r.rendered_hash, r.renderer_fingerprint, r.feature_flags, r.published_at FROM prettynb_notes n JOIN prettynb_revisions r ON n.id=r.note_id AND n.current_revision=r.revision ORDER BY n.canonical_route")
        result, known = [], await self._released_routes()
        known.update(route for row in rows for route in (row["canonical_route"], *json.loads(row["aliases"])))
        for row in rows:
            if row["visibility"] == "public":
                entry = {"pub_name": row["canonical_route"][1:] + ".html", "mod_date": row["published_at"]}
                if detailed:
                    entry.update({key: row[key] for key in ("id", "notebook_id", "title", "source_hash", "rendered_hash", "renderer_fingerprint")})
                    entry.update(revision=row["current_revision"], etag=publication_etag(row),
                                 aliases=json.loads(row["aliases"]), feature_flags=json.loads(row["feature_flags"]))
                result.append(entry)
        for path in sorted(self.pages.iterdir()):
            if path.is_file() and path.suffix == ".html" and SLUG_PATTERN.fullmatch(path.stem) and "/" + path.stem not in known:
                _, stamp = self._legacy(path.stem)
                entry = {"pub_name": path.name, "mod_date": stamp}
                if detailed:
                    entry.update(etag=None, revision=None, source_hash=None, renderer_fingerprint=None,
                                 detail="Restart from stable storage to import this legacy page before checked publishing.")
                result.append(entry)
        return sorted(result, key=lambda item: item["pub_name"])

    async def release_routes(self, name, *, expected_state):
        async with self.lock:
            async with self.database.transaction() as transaction:
                note = await self._note(name, connection=transaction)
                if note is None or state_etag(note) != expected_state:
                    raise RevisionConflict("Publication state changed; refresh the catalog before releasing routes.")
                released = [note["canonical_route"], *json.loads(note["aliases"])]
                for route in released:
                    await transaction.execute(
                        "INSERT INTO prettynb_released_routes (route, note_id) VALUES (?, ?)", [route, note["id"]])
                # Keep the historical row with a key outside the public route grammar.
                await transaction.execute(
                    "UPDATE prettynb_notes SET canonical_route=id, aliases='[]', visibility='deleted' WHERE id=?",
                    [note["id"]])
                return {"id": note["id"], "revision": note["current_revision"], "released_routes": released}

    async def delete(self, name, *, checked=False, expected_etag=None):
        async with self.lock:
            if checked:
                async with self.database.transaction() as transaction:
                    note = await self._note(name, connection=transaction)
                    check_revision(note, expected_etag)
                    await transaction.execute("UPDATE prettynb_notes SET visibility='deleted' WHERE id=?", [note["id"]])
                return True
            note = await self._note(name)
            if note and note["visibility"] == "deleted":
                return False
            if note is None:
                legacy = await self._unclaimed_legacy(name)
                if legacy is None:
                    return False
                body, stamp = legacy
                digest = await asyncio.to_thread(_write_blob, self.blobs, body)
                async with self.database.transaction() as transaction:
                    await self._create(transaction, name, [(digest, body, stamp)], visibility="deleted")
            else:
                await self.database.execute("UPDATE prettynb_notes SET visibility='deleted' WHERE id=?", [note["id"]])
            return True

    async def collect_orphans(self, *, dry_run=True, limit=200):
        """Collect only unreferenced blobs, including all historical revisions."""
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("Orphan collection limit must be 1-200.")
        async with self.lock:
            rows = await self.database.fetch_all(
                """SELECT body_hash FROM prettynb_revisions
                UNION SELECT staged_hash FROM prettynb_publish_items
                WHERE staged_hash IS NOT NULL AND json_extract(entry, '$.kind')='page'""")
            referenced = {row["body_hash"] for row in rows}
            for digest in referenced:
                blob_path(self.blobs, digest)
            blob_path(self.blobs, "0" * 64)
            candidates = sorted(path for path in self.blobs.iterdir() if path.suffix == ".html" and DIGEST_PATTERN.fullmatch(path.stem) and path.stem not in referenced) if self.blobs.exists() else []
            for path in candidates[:limit]:
                await asyncio.to_thread(_read_blob, self.blobs, path.stem)
            if not dry_run:
                for path in candidates[:limit]:
                    path.unlink()
                if candidates:
                    _sync_directory(self.blobs)
            return {"dry_run": dry_run, "orphans": [path.stem for path in candidates[:limit]],
                "count": len(candidates), "truncated": len(candidates) > limit}
