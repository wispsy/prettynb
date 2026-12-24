"""Plan and apply checked local notebook identity reconciliation."""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
import hashlib
import json
from pathlib import Path, PurePosixPath
import stat
from types import SimpleNamespace
from uuid import uuid4

from ._internal import identities, journal, link_repair, links, routes
from .models.components import Link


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
class RouteMapping:
    note_id: str
    source: str
    destination: str
    previous_route: str | None
    proposed_route: str | None
    error: str | None = None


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
    replacements: tuple[link_repair.Replacement, ...] = field(default=(), repr=False)
    diagnostics: tuple[link_repair.RepairDiagnostic, ...] = ()
    route_mappings: tuple[RouteMapping, ...] = ()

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
            "replacements": [item.preview() for item in self.replacements],
            "diagnostics": [asdict(item) for item in self.diagnostics],
            "route_mappings": [asdict(item) for item in self.route_mappings],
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


def _classify(root, index, sources, moves, new_paths, replace_ids):
    live = index.by_path()
    records = (*index.notes, *index.tombstones)
    known_hashes = _group(records, lambda note: note.source_hash)
    source_hashes = _group(sources, lambda path: sources[path].digest)
    keys = _group(sources, lambda path: sources[path].file_key)
    known_keys = _group(records, lambda note: note.file_key)
    conflicts = [IdentityConflict("case-collision", paths) for paths in _case_collisions(sources)]
    blocked = {path for conflict in conflicts for path in conflict.paths}
    strong = {}
    for note in records:
        matches = keys[note.file_key]
        if (len(matches) == 1 and len(known_keys[note.file_key]) == 1
                and matches[0] not in blocked and matches[0] not in new_paths):
            strong[note.id] = matches[0]
    # A current path can contain a different file after an external swap or
    # when a new note was created at the old path. Give observed file identity
    # priority over path continuity when the former live file moved elsewhere.
    departures = {path for path, note in live.items() if note.id in strong and strong[note.id] != path}
    arrivals = {strong[live[path].id] for path in departures}
    existing = {path: note for path, note in live.items()
        if path in sources and path not in departures and path not in arrivals}
    absent = {note.id: note for path, note in live.items() if path not in existing}
    available = set(sources) - set(existing) - blocked
    historical = {**absent, **{note.id: note for note in index.tombstones}}
    history_by_path = _group(historical.values(), lambda note: note.path)
    symlinked = {note.id for note in absent.values() if _through_symlink(root, note.path)}
    conflicts.extend(IdentityConflict("symlink", (absent[note_id].path,), (note_id,))
        for note_id in sorted(symlinked))
    actions = []
    displaced = []
    for path, note_id in sorted(replace_ids.items()):
        if path in blocked or path not in moves.values() or path not in existing or existing[path].id != note_id:
            raise identities.IdentityError(f"Reviewed destination identity does not match the indexed note at {path}.")
        displaced.append(existing.pop(path))
        available.add(path)
        actions.append(IdentityChange("displace", note_id, path, evidence="explicit"))

    def attach(note, path, evidence):
        source = sources[path]
        restored = note.id not in absent
        action = "restore" if restored else "move"
        aliases = note.aliases
        if note.path != path:
            aliases = tuple(dict.fromkeys((*aliases, PurePosixPath(note.path).stem)))
        existing[path] = replace(note, path=path, source_hash=source.digest, file_key=source.file_key, aliases=aliases)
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
        path = strong.get(note.id)
        if path in available:
            attach(note, path, "file-key")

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
        if path in replace_ids:
            continue
        if note.id not in absent:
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
        tombstones=tuple(sorted((*historical.values(), *displaced), key=lambda note: (note.path, note.id))))
    return updated, tuple(sorted(actions, key=lambda action: (action.path, action.action))), tuple(conflicts)


def _read_index(root):
    raw = journal.read_exact(root, identities.METADATA)
    if raw is None:
        raise identities.IdentityError("Run prettynb init before reconciling notebook identities.")
    try:
        return identities.IdentityIndex.from_dict(json.loads(raw)), raw
    except (UnicodeError, json.JSONDecodeError) as error:
        raise identities.IdentityError("Invalid JSON in metadata.json; restore or repair the index.") from error


def _route_mapping(action, config):
    def route(path):
        name = link_repair.target_path(path)
        return routes.route_for(SimpleNamespace(name=name, source_path=path, slugname=Link(name).slugname), config).route

    previous, proposed, errors = None, None, []
    for name, path in (("previous", action.previous_path), ("proposed", action.path)):
        try:
            value = route(path)
        except ValueError as error:
            errors.append(str(error))
        else:
            if name == "previous":
                previous = value
            else:
                proposed = value
    return RouteMapping(action.note_id, action.previous_path, action.path, previous, proposed,
        " ".join(errors) if errors else None)


def _repair(root, index, updated, sources, moved, conflicts):
    if not moved:
        return updated, (), (), ()

    # Reconstruct old path context using the bytes found after the move. A
    # newly written link can already use the new context, so defer links that
    # resolve to different notes in both graphs when their source was edited.
    current, unreadable, diagnostics = {}, set(), []
    for path, observed in sources.items():
        file = root / path
        if identities._signature(file.lstat()) != observed.signature or _through_symlink(root, path):
            raise identities.IdentityError(f"Source changed during link planning: {path}")
        data = file.read_bytes()
        if hashlib.sha256(data).hexdigest() != observed.digest:
            raise identities.IdentityError(f"Source changed during link planning: {path}")
        try:
            current[path] = data.decode("utf-8")
        except UnicodeDecodeError:
            current[path] = ""
            unreadable.add(path)
            diagnostics.append(link_repair.RepairDiagnostic(path, None, path, "invalid-source-encoding", ()))

    old_texts = {note.path: current.get(note.path, "") for note in index.notes}
    previous = index.by_path()
    tombstones = {note.id: note for note in index.tombstones}
    relocated, edited = {}, set()
    for old_path, candidates in _group(moved, lambda action: action.previous_path).items():
        if len(candidates) != 1 or (old_path in current and candidates[0].action == "restore"):
            diagnostics.append(link_repair.RepairDiagnostic(old_path, None, old_path,
                "unavailable-previous-context", tuple(action.path for action in candidates)))
            continue
        action = candidates[0]
        relocated[old_path] = action.path
        old_texts[old_path] = current[action.path]
        if old_path not in previous:
            previous[old_path] = tombstones[action.note_id]

    before_index = replace(index, notes=tuple(previous.values()))
    earlier = links.GraphIndex(old_texts, before_index)
    later = links.GraphIndex(current, updated)
    selected = []
    blocked = {path for conflict in conflicts if conflict.reason == "case-collision" for path in conflict.paths}
    for path, note in previous.items():
        output = relocated.get(path, path)
        if output in current and output not in unreadable and output not in blocked:
            selected.append(path)
            if sources[output].digest != note.source_hash:
                edited.add(path)

    def assets(path):
        return (not identities._SKIP_DIRECTORIES.intersection(path.split("/"))
            and not _through_symlink(root, path) and (root / path).is_file())

    rewritten, replacements, unresolved = link_repair.repair(earlier, later, relocated,
        sorted(selected), edited=edited, assets=assets)
    changes = tuple(journal.FileChange(path, current[path].encode("utf-8"), content,
        stat.S_IMODE(sources[path].signature[2])) for path, content in sorted(rewritten.items()))
    notes = tuple(replace(note, source_hash=hashlib.sha256(rewritten[note.path]).hexdigest(), file_key=None)
        if note.path in rewritten else note for note in updated.notes)
    return replace(updated, notes=notes), changes, replacements, (*diagnostics, *unresolved)


def plan_reconciliation(root, *, moves=None, new_paths=(), replace_ids=None, config=None):
    """Preview reconciliation. Map reviewed source paths or id:UUIDs to current paths."""
    root = Path(root).expanduser().resolve()
    return _plan(root, moves=moves, new_paths=new_paths, replace_ids=replace_ids, config=config)


def _plan(root, *, moves=None, new_paths=(), replace_ids=None, cache=None, config=None):
    journal.ensure_clear(root)
    index, metadata = _read_index(root)
    if moves is not None and (not isinstance(moves, Mapping)
            or any(not isinstance(key, str) or not isinstance(value, str) for key, value in moves.items())):
        raise identities.IdentityError("Moves must map previous paths or id:UUID selectors to current paths.")
    if not isinstance(new_paths, (list, tuple, set, frozenset)):
        raise identities.IdentityError("new_paths must be a collection of notebook-relative Markdown paths.")
    moves = dict(moves or {})
    new_paths = {identities._relative_path(path) for path in new_paths}
    if replace_ids is not None and not isinstance(replace_ids, Mapping):
        raise identities.IdentityError("replace_ids must map current destination paths to their reviewed UUIDs.")
    replace_ids = {identities._relative_path(path): identities._uuid(note_id)
        for path, note_id in (replace_ids or {}).items()}
    sources = identities.observe_sources(root, cache)
    updated, actions, conflicts = _classify(root, index, sources, moves, new_paths, replace_ids)
    moved = tuple(action for action in actions if action.previous_path is not None and action.previous_path != action.path)
    updated, changes, replacements, diagnostics = _repair(root, index, updated, sources, moved, conflicts)
    mappings = tuple(_route_mapping(action, config or {}) for action in moved)
    after = identities.index_bytes(updated) if updated != index or json.loads(metadata)["version"] == 1 else metadata
    if after != metadata:
        changes += (journal.FileChange(identities.METADATA, metadata, after),)
    frozen_sources = tuple(sorted(sources.items()))
    metadata_hash = hashlib.sha256(metadata).hexdigest()
    token_payload = (str(root), metadata_hash,
        [(path, source.signature, source.digest, source.file_key) for path, source in frozen_sources],
        sorted(moves.items()), sorted(new_paths), sorted(replace_ids.items()), [asdict(mapping) for mapping in mappings],
        [(change.path, journal._digest(change.after)) for change in changes if change.path != identities.METADATA])
    token = hashlib.sha256(json.dumps(token_payload, ensure_ascii=False).encode("utf-8")).hexdigest()
    return ReconciliationPlan(root, index.notebook_id, token, actions, conflicts, metadata_hash,
        frozen_sources, changes, replacements, diagnostics, mappings)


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
            rewritten = {change.path: journal._digest(change.after) for change in plan._changes
                if change.path != identities.METADATA}

            def check_before_metadata():
                actual = identities.observe_sources(root, expected)
                if actual.keys() != expected.keys() or any(
                    actual[path].digest != rewritten[path] if path in rewritten else actual[path] != source
                    for path, source in expected.items()
                ):
                    raise identities.IdentityError("Sources changed during reconciliation; review the operation before recovery.")

            journal.recover(root, operation_id, before_metadata=check_before_metadata)
    return {**plan.preview(), "dry_run": False, "operation_id": operation_id}
