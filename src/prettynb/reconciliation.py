"""Plan and apply checked local notebook identity reconciliation."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from ._internal import identities, journal


@dataclass(frozen=True)
class IdentityChange:
    action: str
    note_id: str
    path: str
    previous_path: str | None = None
    evidence: str | None = None
    content_matches: bool | None = None


@dataclass(frozen=True)
class IdentityConflict:
    reason: str
    paths: tuple[str, ...]
    note_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReconciliationPlan:
    """Immutable, local snapshot. Use preview() for a JSON-compatible report."""

    root: Path
    notebook_id: str
    token: str
    actions: tuple[IdentityChange, ...]
    conflicts: tuple[IdentityConflict, ...]
    _metadata_hash: str = field(repr=False)
    _sources: tuple[tuple[str, identities.SourceObservation], ...] = field(repr=False)
    _changes: tuple[journal.FileChange, ...] = field(repr=False)

    @property
    def changed_files(self):
        return tuple(change.path for change in self._changes)

    def preview(self):
        return {
            "notebook_id": self.notebook_id,
            "token": self.token,
            "actions": [asdict(action) for action in self.actions],
            "conflicts": [
                {"reason": conflict.reason, "paths": list(conflict.paths), "note_ids": list(conflict.note_ids)}
                for conflict in self.conflicts
            ],
            "changed_files": list(self.changed_files),
            "dry_run": True,
        }


def _group(items, key):
    groups = defaultdict(list)
    for item in items:
        value = key(item)
        if value is not None:
            groups[value].append(item)
    return groups


def _case_collisions(paths):
    directories = defaultdict(set)
    for path in paths:
        parts = path.split("/")
        for end in range(1, len(parts) + 1):
            prefix = "/".join(parts[:end])
            directories[prefix.casefold()].add(prefix)
    collisions = defaultdict(list)
    for path in paths:
        parts = path.split("/")
        for end in range(1, len(parts) + 1):
            folded = "/".join(parts[:end]).casefold()
            if len(directories[folded]) > 1:
                collisions[folded].append(path)
    return tuple(tuple(group) for _, group in sorted(collisions.items()))


def _through_symlink(root, path):
    current = root
    for part in path.split("/"):
        current /= part
        if current.is_symlink() or current.is_junction():
            return True
    return False


def _classify(root, index, sources, moves, new_paths):
    live = index.by_path()
    existing = {path: note for path, note in live.items() if path in sources}
    absent = {note.id: note for path, note in live.items() if path not in sources}
    available = set(sources) - set(existing)
    historical = {**absent, **{note.id: note for note in index.tombstones}}
    history_by_path = _group(historical.values(), lambda note: note.path)
    known_hashes = _group((*index.notes, *index.tombstones), lambda note: note.source_hash)
    source_hashes = _group(sources, lambda path: sources[path].digest)
    keys = _group(sources, lambda path: sources[path].file_key)
    known_keys = _group((*index.notes, *index.tombstones), lambda note: note.file_key)
    conflicts = [IdentityConflict("case-collision", paths) for paths in _case_collisions(sources)]
    blocked = {path for conflict in conflicts for path in conflict.paths}
    symlinked = {note.id for note in absent.values() if _through_symlink(root, note.path)}
    conflicts.extend(IdentityConflict("symlink", (absent[note_id].path,), (note_id,))
        for note_id in sorted(symlinked))
    available -= blocked
    actions = []

    def attach(note, path, evidence):
        source = sources[path]
        restored = note.id not in absent
        action = "restore" if restored else "move"
        existing[path] = replace(note, path=path, source_hash=source.digest, file_key=source.file_key)
        actions.append(IdentityChange(action, note.id, path, note.path, evidence, note.source_hash == source.digest))
        del historical[note.id]
        available.remove(path)

    for old, path in sorted(moves.items()):
        path = identities._relative_path(path)
        if old.startswith("id:"):
            candidates = [historical[old[3:]]] if old[3:] in historical else []
        else:
            candidates = [note for note in history_by_path[identities._relative_path(old)] if note.id in historical]
        if len(candidates) != 1 or path not in available or path in new_paths:
            raise identities.IdentityError(f"Mapping {old!r} to {path!r} requires one missing identity and one available destination.")
        attach(candidates[0], path, "explicit")

    if new_paths - available:
        raise identities.IdentityError("Explicit new paths must be available, unindexed Markdown files.")

    for note in tuple(historical.values()):
        matches = keys[note.file_key]
        if (len(matches) == 1 and len(known_keys[note.file_key]) == 1
                and matches[0] in available and matches[0] not in new_paths):
            attach(note, matches[0], "file-key")

    # Restore the same exact path before considering evidence across paths.
    restored_paths = _group(historical.values(), lambda note: (note.path, note.source_hash))
    for path in sorted(available - new_paths):
        matches = restored_paths[path, sources[path].digest]
        if len(matches) == 1:
            attach(matches[0], path, "original-path-and-content")

    remaining_hashes = _group(historical.values(), lambda note: note.source_hash)
    for digest, notes in remaining_hashes.items():
        matches = [path for path in source_hashes[digest] if path in available and path not in new_paths]
        if not matches:
            continue
        if len(known_hashes[digest]) == len(source_hashes[digest]) == 1:
            attach(notes[0], matches[0], "unique-content")
        else:
            paths = tuple(sorted({*(note.path for note in notes), *matches}))
            conflicts.append(IdentityConflict("ambiguous-content", paths, tuple(sorted(note.id for note in notes))))
            available.difference_update(matches)

    for path, note in live.items():
        if path in sources:
            source = sources[path]
            existing[path] = replace(note, source_hash=source.digest, file_key=source.file_key)
            if note.source_hash != source.digest:
                actions.append(IdentityChange("edit", note.id, path))
        elif note.id in historical:
            actions.append(IdentityChange("remove", note.id, path))

    for path in sorted(available):
        source = sources[path]
        note = identities.NoteIdentity(str(uuid4()), path, source.digest, file_key=source.file_key)
        existing[path] = note
        action = "copy" if any(other != path for other in source_hashes[source.digest]) else "add"
        actions.append(IdentityChange(action, note.id, path))

    updated = replace(index, notes=tuple(existing[path] for path in sorted(existing)),
        tombstones=tuple(sorted(historical.values(), key=lambda note: (note.path, note.id))))
    return updated, tuple(sorted(actions, key=lambda action: (action.path, action.action))), tuple(conflicts)


def _read_index(root):
    raw = journal.read_exact(root, identities.METADATA)
    if raw is None:
        raise identities.IdentityError("Run prettynb init before reconciling notebook identities.")
    try:
        return identities.IdentityIndex.from_dict(json.loads(raw)), raw
    except (UnicodeError, json.JSONDecodeError) as error:
        raise identities.IdentityError("Invalid JSON in metadata.json; restore or repair the index.") from error


def plan_reconciliation(root, *, moves=None, new_paths=()):
    """Preview reconciliation. Map reviewed source paths or id:UUIDs to current paths."""
    root = Path(root).expanduser().resolve()
    return _plan(root, moves=moves, new_paths=new_paths)


def _plan(root, *, moves=None, new_paths=(), cache=None):
    journal.ensure_clear(root)
    index, metadata = _read_index(root)
    if moves is not None and (not isinstance(moves, Mapping)
            or any(not isinstance(key, str) or not isinstance(value, str) for key, value in moves.items())):
        raise identities.IdentityError("Moves must map previous paths or id:UUID selectors to current paths.")
    moves = dict(moves or {})
    new_paths = {identities._relative_path(path) for path in new_paths}
    sources = identities.observe_sources(root, cache)
    updated, actions, conflicts = _classify(root, index, sources, moves, new_paths)
    after = identities.index_bytes(updated) if updated != index or json.loads(metadata)["version"] == 1 else metadata
    changes = (journal.FileChange(identities.METADATA, metadata, after),) if after != metadata else ()
    frozen_sources = tuple(sorted(sources.items()))
    metadata_hash = hashlib.sha256(metadata).hexdigest()
    token_payload = (str(root), metadata_hash,
        [(path, source.signature, source.digest, source.file_key) for path, source in frozen_sources],
        sorted(moves.items()), sorted(new_paths))
    token = hashlib.sha256(json.dumps(token_payload, ensure_ascii=False).encode("utf-8")).hexdigest()
    return ReconciliationPlan(root, index.notebook_id, token, actions, conflicts, metadata_hash, frozen_sources, changes)


def apply_reconciliation(plan):
    """Apply a fresh, reviewed plan. Return its report and optional journal ID."""
    if not isinstance(plan, ReconciliationPlan):
        raise TypeError("Expected a ReconciliationPlan.")
    root = plan.root
    expected = dict(plan._sources)
    with identities.identity_operation(root) as metadata:
        _, current = _read_index(root)
        if (metadata != current or identities.observe_sources(root, expected) != expected
                or hashlib.sha256(metadata).hexdigest() != plan._metadata_hash):
            raise identities.IdentityError("Reconciliation plan is stale; preview a new plan.")
        operation_id = None
        if plan._changes:
            operation_id = journal.prepare(root, plan._changes, source=None, destination=None, kind="reconcile")
            journal.recover(root, operation_id)
    return {**plan.preview(), "dry_run": False, "operation_id": operation_id}
