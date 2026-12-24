"""Bounded, rebuildable views of the currently visible publication catalog."""

import asyncio
import json
import re
import stat
from dataclasses import dataclass
from html.parser import HTMLParser

from prettynb.models.components import Tag

from .catalog import _read_blob, blob_path

MAX_DOCUMENTS = 5_000
MAX_INDEX_BYTES = 16 * 1024 * 1024
MAX_DERIVATIVE_BYTES = 48 * 1024 * 1024
FIELDS = ("any", "title", "content", "tag")
MAX_HEADINGS = 100
MAX_LINKS = 200
AUDIT_BATCH = 16


class IndexCapacityError(RuntimeError):
    """The active notebook exceeds the supported simple-index limits."""


class _VisibleText(HTMLParser):
    HIDDEN = {"script", "style", "template", "head"}
    BLOCKS = {"p", "div", "br", "li", "pre", "blockquote", "tr", "td", "th",
              "h1", "h2", "h3", "h4", "h5", "h6", "hr", "section", "article"}
    TAG_LITERALS = {"code", "pre", "a"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.tag_parts = []
        self.hidden = 0
        self.literal = 0
        self.headings = []
        self.links = []
        self.anchors = set()
        self.heading = None

    def handle_starttag(self, tag, attrs):
        if tag in self.HIDDEN:
            self.hidden += 1
        if not self.hidden and not self.literal:
            if tag == "a" and len(self.links) < MAX_LINKS:
                href = next((value for name, value in attrs if name == "href"), None)
                if isinstance(href, str) and len(href) <= 2_000 and href not in self.links:
                    self.links.append(href)
            if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                self._finish_heading()
                anchor = next((value for name, value in attrs if name == "id"), None)
                if not isinstance(anchor, str) or not 1 <= len(anchor) <= 200 or any(character.isspace() or ord(character) < 32 for character in anchor) or anchor in self.anchors:
                    anchor = None
                if anchor is not None:
                    self.anchors.add(anchor)
                self.heading = (tag, int(tag[1]), anchor, [])
        if tag in self.TAG_LITERALS:
            self.literal += 1
            self.tag_parts.append(" ")
        if not self.hidden and tag in self.BLOCKS:
            self.parts.append(" ")
            self.tag_parts.append(" ")

    def handle_endtag(self, tag):
        if not self.hidden and self.heading is not None and tag == self.heading[0]:
            self._finish_heading()
        if tag in self.HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        if tag in self.TAG_LITERALS:
            self.literal = max(0, self.literal - 1)
            self.tag_parts.append(" ")
        if not self.hidden and tag in self.BLOCKS:
            self.parts.append(" ")
            self.tag_parts.append(" ")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, text):
        if not self.hidden:
            self.parts.append(text)
            if self.heading is not None:
                self.heading[3].append(text)
            if not self.literal:
                self.tag_parts.append(text)

    def _finish_heading(self):
        if self.heading is not None:
            _, level, anchor, parts = self.heading
            title = re.sub(r"\s+", " ", "".join(parts)).strip()[:200]
            if title and len(self.headings) < MAX_HEADINGS:
                self.headings.append(PublicHeading(level, title, anchor))
            self.heading = None

    def close(self):
        super().close()
        self._finish_heading()


@dataclass(frozen=True)
class PublicHeading:
    level: int
    title: str
    anchor: str | None


@dataclass(frozen=True)
class PublicDocument:
    route: str
    title: str
    text: str
    tags: tuple[str, ...]
    aliases: tuple[str, ...]
    headings: tuple[PublicHeading, ...] = ()
    links: tuple[str, ...] = ()


PUBLIC_INDEX_TABLES = (
    """CREATE TABLE prettynb_public_generation (
        slot INTEGER PRIMARY KEY CHECK (slot=1),
        generation INTEGER NOT NULL
    )""",
    "INSERT INTO prettynb_public_generation VALUES (1, 1)",
    """CREATE TABLE prettynb_public_changes (
        note_id TEXT PRIMARY KEY,
        generation INTEGER NOT NULL
    )""",
    """INSERT INTO prettynb_public_changes
        SELECT id, 1 FROM prettynb_notes WHERE visibility='public'""",
    "CREATE INDEX prettynb_public_changes_generation ON prettynb_public_changes(generation)",
    """CREATE TABLE prettynb_public_derivatives (
        note_id TEXT PRIMARY KEY REFERENCES prettynb_notes(id) ON DELETE CASCADE,
        body_hash TEXT NOT NULL,
        stamp TEXT NOT NULL,
        data TEXT NOT NULL
    )""",
)
PUBLIC_INDEX_SCHEMA = (
    *PUBLIC_INDEX_TABLES,
    *(
        f"""CREATE TRIGGER prettynb_public_{event.split()[0].lower()}{suffix}
        AFTER {event} ON {table} WHEN {condition}
        BEGIN
            UPDATE prettynb_public_generation SET generation=generation+1;
            INSERT INTO prettynb_public_changes (note_id, generation)
            SELECT {identity}, generation FROM prettynb_public_generation WHERE slot=1
            ON CONFLICT(note_id) DO UPDATE SET generation=excluded.generation;
        END"""
        for event, suffix, table, condition, identity in (
            ("INSERT", "", "prettynb_notes", "new.visibility='public'", "new.id"),
            ("UPDATE OF current_revision, canonical_route, aliases, title, visibility",
             "", "prettynb_notes", "old.visibility='public' OR new.visibility='public'", "new.id"),
            ("DELETE", "", "prettynb_notes", "old.visibility='public'", "old.id"),
            ("UPDATE OF body_hash", "_body", "prettynb_revisions",
             """new.body_hash<>old.body_hash AND EXISTS (
                 SELECT 1 FROM prettynb_notes WHERE id=new.note_id
                 AND current_revision=new.revision AND visibility='public')""",
             "new.note_id"),
        )
    ),
)


def prepare_derivative(body):
    parser = _VisibleText()
    parser.feed(body)
    parser.close()
    text = re.sub(r"\s+", " ", "".join(parser.parts)).strip()
    tags = sorted({tag.casefold() for tag in Tag.collect_tags("".join(parser.tag_parts))})
    headings = [(heading.level, heading.title, heading.anchor) for heading in parser.headings]
    return json.dumps([text, tags, headings, parser.links], ensure_ascii=False, separators=(",", ":"))


async def save_derivative(connection, note_id, digest, stamp, derivative):
    await connection.execute(
        """INSERT INTO prettynb_public_derivatives VALUES (?, ?, ?, ?)
        ON CONFLICT(note_id) DO UPDATE SET body_hash=excluded.body_hash,
            stamp=excluded.stamp, data=excluded.data""",
        [note_id, digest, json.dumps(stamp), derivative],
    )


def _blob_stamp(store, digest):
    path = blob_path(store.blobs, digest)
    stamp = path.lstat()
    if not stat.S_ISREG(stamp.st_mode):
        raise RuntimeError("Publication blobs must be regular files.")
    return stamp.st_dev, stamp.st_ino, stamp.st_size, stamp.st_mtime_ns, stamp.st_ctime_ns


def _audit(store, expected):
    for digest, stamp in expected:
        if _blob_stamp(store, digest) != stamp:
            _read_blob(store.blobs, digest)


def _entries(store, rows, cached, size, *, rebuild):
    entries, updates = {}, []
    size -= sum(cached[row["note_id"]][3] for row in rows if row["note_id"] in cached)
    for row in rows:
        identity = row["note_id"]
        digest = row["body_hash"]
        previous = cached.get(identity)
        if digest is None:
            entries[identity] = None
            continue
        route, title, aliases = row["canonical_route"], row["title"], tuple(json.loads(row["aliases"]))
        if previous and previous[0] == digest and not rebuild:
            _, stamp, document, _ = previous
            if (route, title, aliases) == (document.route, document.title, document.aliases):
                entries[identity] = previous
                size += previous[3]
                PublicIndex._check_size(0, size)
                continue
            text, tags, headings, links = document.text, document.tags, document.headings, document.links
        else:
            stamp = _blob_stamp(store, digest)
            data = row["data"]
            if rebuild or data is None:
                data = prepare_derivative(_read_blob(store.blobs, digest))
                updates.append((identity, digest, stamp, data))
            elif tuple(json.loads(row["stamp"])) != stamp:
                _read_blob(store.blobs, digest)
                updates.append((identity, digest, stamp, data))
            text, tags, headings, links = json.loads(data)
            tags, links = tuple(tags), tuple(links)
            headings = tuple(PublicHeading(*heading) for heading in headings)
        entry_size = len(text.encode("utf-8")) + len(title.encode("utf-8"))
        entry_size += sum(len(link.encode("utf-8")) for link in links)
        entry_size += sum(len((heading.anchor or "").encode("utf-8")) for heading in headings)
        size += entry_size
        PublicIndex._check_size(0, size)
        entries[identity] = (digest, stamp, PublicDocument(route, title, text, tags, aliases, headings, links), entry_size)
    return entries, updates


class PublicIndex:
    """Use one committed generation for every anonymous view."""

    def __init__(self, store):
        self.store = store
        self.signature = None
        self.documents = ()
        self.entries = {}
        self.audit_entries = ()
        self.audit_cursor = 0
        self.size = 0
        self.lock = asyncio.Lock()
        self.navigation_cache = None

    async def _generation(self):
        row, = await self.store.database.fetch_all(
            "SELECT generation FROM prettynb_public_generation WHERE slot=1")
        return row["generation"]

    async def _changes(self, since, *, rebuild):
        rows = await self.store.database.fetch_all(
            """WITH changes AS (
                SELECT c.note_id, n.canonical_route, n.title, n.aliases, r.body_hash, d.stamp, d.data,
                    coalesce(length(CAST(d.data AS BLOB)), 0) AS bytes
                FROM prettynb_public_changes c
                LEFT JOIN prettynb_notes n ON c.note_id=n.id AND n.visibility='public'
                LEFT JOIN prettynb_revisions r ON n.id=r.note_id AND n.current_revision=r.revision
                LEFT JOIN prettynb_public_derivatives d ON n.id=d.note_id AND r.body_hash=d.body_hash AND NOT ?
                WHERE c.generation>? AND (?<>0 OR n.id IS NOT NULL)
                LIMIT ?
            ), measured AS (
                SELECT *, sum(bytes) OVER (ORDER BY note_id) AS transferred FROM changes
            )
            SELECT g.generation, note_id, canonical_route, title, aliases, body_hash, stamp,
                CASE WHEN transferred<=? THEN data END AS data, transferred
            FROM prettynb_public_generation g LEFT JOIN measured ON true WHERE g.slot=1""",
            [rebuild, since, since, MAX_DOCUMENTS + 1, MAX_DERIVATIVE_BYTES],
        )
        return rows[0]["generation"], [row for row in rows if row["note_id"] is not None]

    async def _save(self, updates):
        # Fill missing derivatives in bounded statements. A concurrent writer
        # may have replaced a head while its previous body was being parsed.
        for start in range(0, len(updates), 32):
            await self.store.database.execute(
                """INSERT INTO prettynb_public_derivatives (note_id, body_hash, stamp, data)
                SELECT n.id, r.body_hash, json_extract(j.value, '$[2]'), json_extract(j.value, '$[3]')
                FROM json_each(?) j JOIN prettynb_notes n ON n.id=json_extract(j.value, '$[0]')
                JOIN prettynb_revisions r ON n.id=r.note_id AND n.current_revision=r.revision
                WHERE n.visibility='public' AND r.body_hash=json_extract(j.value, '$[1]')
                ON CONFLICT(note_id) DO UPDATE SET body_hash=excluded.body_hash,
                    stamp=excluded.stamp, data=excluded.data""",
                [json.dumps(updates[start:start + 32], ensure_ascii=False)],
            )

    @staticmethod
    def _check_size(count, size):
        if count > MAX_DOCUMENTS:
            raise IndexCapacityError("Public index exceeds the 5,000-publication limit.")
        if size > MAX_INDEX_BYTES:
            raise IndexCapacityError("Public index exceeds the 16 MiB visible-text limit.")

    async def snapshot(self, *, rebuild=False):
        async with self.lock:
            if not rebuild and await self._generation() == self.signature:
                self._check_size(len(self.documents), self.size)
                stop = self.audit_cursor + AUDIT_BATCH
                await asyncio.to_thread(_audit, self.store, self.audit_entries[self.audit_cursor:stop])
                self.audit_cursor = stop if stop < len(self.audit_entries) else 0
                return self.documents
            since = (self.signature or 0) if not rebuild else 0
            generation, rows = await self._changes(since, rebuild=rebuild)
            if since and len(rows) > MAX_DOCUMENTS:
                since = 0
                generation, rows = await self._changes(since, rebuild=rebuild)
            self._check_size(len(rows), 0)
            if any(row["transferred"] > MAX_DERIVATIVE_BYTES for row in rows):
                raise IndexCapacityError("Public index exceeds the 48 MiB derivative limit.")
            cached = self.entries if since else {}
            changes, updates = await asyncio.to_thread(
                _entries, self.store, rows, cached, self.size if since else 0, rebuild=rebuild)
            entries = dict(cached)
            for identity, entry in changes.items():
                if entry is None:
                    entries.pop(identity, None)
                else:
                    entries[identity] = entry
            size = sum(entry[3] for entry in entries.values())
            self._check_size(len(entries), size)
            await self._save(updates)
            self.signature, self.entries, self.size = generation, entries, size
            self.documents = tuple(sorted((entry[2] for entry in entries.values()), key=lambda doc: doc.route))
            self.audit_entries = tuple(dict((entry[0], entry[1]) for entry in entries.values()).items())
            return self.documents


def normalize_tags(tags):
    if isinstance(tags, str):
        tags = (tags,)
    if not isinstance(tags, (list, tuple)) or len(tags) > 10:
        raise ValueError("Use at most 10 exact tag filters.")
    result = set()
    for tag in tags:
        if tag == "":
            continue
        if not isinstance(tag, str) or not re.fullmatch(r"#?[A-Za-z]{1,64}", tag):
            raise ValueError("Tag filters contain 1-64 ASCII letters, optionally preceded by #.")
        result.add(tag.lstrip("#").casefold())
    return tuple(sorted(result))


def validate_search(query, field, tags, limit, offset):
    if not isinstance(query, str) or not query.strip() or not 1 <= len(query) <= 512:
        raise ValueError("Search query must contain 1-512 characters and cannot be blank.")
    if field not in FIELDS:
        raise ValueError("Search field must be any, title, content or tag.")
    if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or not 0 <= offset <= 10_000:
        raise ValueError("Search requires limit 1-100 and offset 0-10000.")
    return normalize_tags(tags)


def _excerpt(text, folded_position):
    position = 0
    folded = 0
    for position, character in enumerate(text):
        folded += len(character.casefold())
        if folded > folded_position:
            break
    start, end = max(0, position - 60), min(len(text), position + 140)
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def search_documents(documents, query, *, field="any", tags=(), limit=20, offset=0):
    tags = validate_search(query, field, tags, limit, offset)
    needle = query.casefold()
    matches = []
    total = 0
    for document in documents:
        if not set(tags).issubset(document.tags):
            continue
        values = {"title": document.title, "content": document.text,
                  "tag": " ".join("#" + tag for tag in document.tags)}
        fields = ("title", "content", "tag") if field == "any" else (field,)
        found = next(((name, values[name].casefold().find(needle)) for name in fields
                      if needle in values[name].casefold()), None)
        if found is None:
            continue
        if offset <= total < offset + limit:
            name, position = found
            matches.append({"route": document.route, "title": document.title,
                            "field": name, "excerpt": _excerpt(values[name], position),
                            "tags": list(document.tags)})
        total += 1
    return {"query": query, "field": field, "tags": list(tags), "total": total,
            "limit": limit, "offset": offset, "hits": matches}
