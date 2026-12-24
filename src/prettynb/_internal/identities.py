"""Versioned local identities, independent of names and authorization."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import stat
import tempfile
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from uuid import UUID, uuid4

from prettynb._internal import storage as _storage, journal as _journal


class IdentityError(ValueError):
	"""Identity state needs explicit repair; Markdown remains readable."""


_SKIP_DIRECTORIES = {".prettynb", ".pnbp", ".git", ".obsidian", "__pycache__"}
METADATA = ".prettynb/metadata.json"


def _uuid(value):
	try:
		if not isinstance(value, str):
			raise ValueError
		return str(UUID(value))
	except ValueError as error:
		raise IdentityError("Invalid UUID in metadata.json; restore a verified index or repair it explicitly.") from error


def _relative_path(value):
	if not isinstance(value, str) or any(char in value for char in "\\\x00:"):
		raise IdentityError("Identity paths must be relative POSIX Markdown paths.")
	path = PurePosixPath(value)
	if path.is_absolute() or any(part in {"", ".", ".."} | _SKIP_DIRECTORIES for part in value.split("/")) or path.suffix.lower() != ".md":
		raise IdentityError("Identity paths must stay inside the notebook and outside reserved state directories.")
	return path.as_posix()


@dataclass(frozen=True)
class NoteIdentity:
	id: str
	path: str
	source_hash: str | None = None
	title: str | None = None
	aliases: tuple[str, ...] = ()
	route: str | None = None
	file_key: str | None = None

	def to_dict(self):
		return {"id": self.id, "path": self.path, "source_hash": self.source_hash,
			"title": self.title, "aliases": list(self.aliases), "route": self.route,
			**({"file_key": self.file_key} if self.file_key is not None else {})}


@dataclass(frozen=True)
class IdentityIndex:
	notebook_id: str
	notes: tuple[NoteIdentity, ...]
	tombstones: tuple[NoteIdentity, ...] = ()

	def by_path(self):
		return {note.path: note for note in self.notes}

	def to_dict(self):
		return {"version": 2, "notebook_id": self.notebook_id,
			"notes": [note.to_dict() for note in sorted(self.notes, key=lambda note: note.path)],
			"tombstones": [note.to_dict() for note in sorted(self.tombstones, key=lambda note: (note.path, note.id))]}

	@classmethod
	def from_dict(cls, data):
		fields = {"version", "notebook_id", "notes"}
		version = data.get("version") if isinstance(data, dict) else None
		if type(version) is not int or version not in (1, 2) or set(data) != (fields if version == 1 else fields | {"tombstones"}):
			raise IdentityError("Unsupported or invalid metadata.json schema; restore a verified index.")
		if not isinstance(data["notes"], list) or not isinstance(data.get("tombstones", []), list):
			raise IdentityError("metadata.json notes and tombstones must be arrays.")
		notebook_id = _uuid(data["notebook_id"])
		ids, paths, notes, tombstones = {notebook_id}, set(), [], []
		allowed = {"id", "path", "source_hash", "title", "aliases", "route"}
		if version == 2:
			allowed.add("file_key")
		for number, value in enumerate((*data["notes"], *data.get("tombstones", []))):
			live = number < len(data["notes"])
			if not isinstance(value, dict) or not {"id", "path"} <= set(value) or set(value) - allowed:
				raise IdentityError("Invalid note identity fields; credentials cannot be stored in metadata.json.")
			note_id, path = _uuid(value["id"]), _relative_path(value["path"])
			if note_id in ids or (live and path in paths):
				raise IdentityError("Duplicate identity or note path in metadata.json; restore or repair the index explicitly.")
			digest = value.get("source_hash")
			aliases = value.get("aliases", [])
			file_key = value.get("file_key")
			if any(item is not None and (not isinstance(item, str) or not re.fullmatch(r"[a-f0-9]{64}", item)) for item in (digest, file_key)):
				raise IdentityError("Invalid source hash or file key in metadata.json.")
			if any(value.get(key) is not None and not isinstance(value[key], str) for key in ("title", "route")) or not isinstance(aliases, list) or any(not isinstance(alias, str) for alias in aliases):
				raise IdentityError("Identity title/route must be strings; aliases must be a string array.")
			ids.add(note_id)
			if live:
				paths.add(path)
			(notes if live else tombstones).append(NoteIdentity(note_id, path, digest, value.get("title"), tuple(aliases), value.get("route"), file_key))
		return cls(notebook_id, tuple(notes), tuple(tombstones))


def load_index(root):
	path = Path(root) / METADATA
	if path.parent.is_symlink() or path.parent.is_junction() or path.is_symlink():
		raise IdentityError("Refusing a symlinked identity index; restore a regular metadata.json file.")
	if not path.exists():
		return None
	try:
		return IdentityIndex.from_dict(json.loads(path.read_text(encoding="utf-8")))
	except (UnicodeError, json.JSONDecodeError) as error:
		raise IdentityError("Invalid JSON in metadata.json; keep the original and restore or repair the index.") from error
	except OSError as error:
		raise IdentityError("Cannot read metadata.json; preserve it and check its permissions before retrying.") from error


@dataclass(frozen=True)
class SourceObservation:
	signature: tuple[int, ...]
	digest: str
	file_key: str | None


def _signature(info):
	return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
		info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _file_key(scope, info):
	# Inode reuse can make a new file look like an edited move. Require a
	# creation time as well, and keep the evidence local to this vault root.
	birth = getattr(info, "st_birthtime_ns", None)
	if birth is None and hasattr(info, "st_birthtime"):
		birth = round(info.st_birthtime * 1_000_000_000)
	if not birth or not info.st_ino or info.st_nlink != 1:
		return None
	return hashlib.sha256(repr((scope, info.st_dev, info.st_ino, birth)).encode()).hexdigest()


def _file_scope(root):
	info = root.stat()
	return platform.node(), str(root), info.st_dev, info.st_ino


def observe_sources(root, cache=None):
	root = Path(root).expanduser().resolve()
	if not root.exists():
		return {}
	scope = _file_scope(root)
	cache = cache if cache is not None else {}
	notebook = SimpleNamespace(NOTE_PATH=str(root), config={"NOTE_NESTED": "all"}, SKIP_DIRECTORIES=_SKIP_DIRECTORIES)
	files = {}
	for path in _storage.iter_note_files(notebook):
		before = path.lstat()
		if not stat.S_ISREG(before.st_mode):
			continue
		rel = _relative_path(path.relative_to(root).as_posix())
		signature = _signature(before)
		previous = cache.get(rel)
		if previous is not None and previous.signature == signature:
			files[rel] = previous
			continue
		with path.open("rb") as stream:
			opened = _signature(os.fstat(stream.fileno()))
			# Windows descriptor and path stats can report different file IDs
			# and timestamps for the same file. Compare like observations there.
			if (os.name != "nt" and opened != signature) or _signature(path.lstat()) != signature:
				raise IdentityError(f"Source changed during reconciliation scan: {rel}")
			digest = hashlib.file_digest(stream, "sha256").hexdigest()
			if _signature(os.fstat(stream.fileno())) != opened or _signature(path.lstat()) != signature:
				raise IdentityError(f"Source changed during reconciliation scan: {rel}")
		files[rel] = SourceObservation(signature, digest, _file_key(scope, before))
	return files


def _snapshot(root):
	return {path: observation.digest for path, observation in observe_sources(root).items()}


def index_bytes(index):
	data = index.to_dict()
	IdentityIndex.from_dict(data)
	return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def identity_status(root, *, limit=200):
	if type(limit) is not int or not 1 <= limit <= 200:
		raise ValueError("Identity status limit must be 1-200.")
	try:
		index = load_index(root)
	except IdentityError as error:
		return {"state": "invalid", "message": str(error), "notebook_id": None}
	if index is None:
		return {"state": "missing", "message": "Run prettynb init PATH to initialize identities explicitly.", "notebook_id": None}
	files, records = _snapshot(root), index.by_path()
	missing = sorted(set(records) - set(files))
	unindexed = sorted(set(files) - set(records))
	all_counts = Counter(files.values())
	historical = [records[path] for path in missing] + list(index.tombstones)
	historical_counts = Counter(note.source_hash for note in historical)
	new_by_hash = defaultdict(list)
	for path in unindexed:
		new_by_hash[files[path]].append(path)
	candidates = []
	for note in historical:
		digest = note.source_hash
		matches = new_by_hash[digest]
		if matches:
			candidates.append({"from": note.path, "note_id": note.id, "candidates": matches[:limit],
				"ambiguous": all_counts[digest] != 1 or historical_counts[digest] != 1,
				"candidate_count": len(matches)})
	return {"state": "initialized", "notebook_id": index.notebook_id,
		"missing": missing[:limit], "unindexed": unindexed[:limit], "rename_candidates": candidates[:limit],
		"tombstones": [{"path": note.path, "note_id": note.id} for note in index.tombstones[:limit]],
		"missing_count": len(missing), "unindexed_count": len(unindexed),
		"tombstone_count": len(index.tombstones),
		"truncated": max(len(missing), len(unindexed), len(candidates), len(index.tombstones)) > limit}


@contextmanager
def identity_operation(root, *, recovery=False):
	state = Path(root) / ".prettynb"
	if state.is_symlink() or state.is_junction():
		raise IdentityError("Refusing to write identity state through a symlinked directory.")
	state.mkdir(parents=True, exist_ok=True, mode=0o700)
	lock = state / "metadata.lock"
	try:
		fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
	except FileExistsError as error:
		raise IdentityError("Identity operation in progress or interrupted; inspect .prettynb/metadata.lock before retrying.") from error
	try:
		os.close(fd)
		if not recovery:
			try:
				_journal.ensure_clear(root)
			except _journal.JournalError as error:
				raise IdentityError(str(error)) from error
		path = state / "metadata.json"
		if path.is_symlink():
			raise IdentityError("Refusing a symlinked identity index.")
		yield path.read_bytes() if path.exists() else None
	finally:
		lock.unlink(missing_ok=True)


def _write_index(root, index, expected_bytes):
	path = Path(root) / ".prettynb" / "metadata.json"
	if path.is_symlink():
		raise IdentityError("Refusing to replace a symlinked identity index.")
	fd, temporary = tempfile.mkstemp(prefix=".metadata-", suffix=".tmp", dir=path.parent)
	try:
		with os.fdopen(fd, "wb") as stream:
			stream.write(index_bytes(index))
			stream.flush()
			os.fsync(stream.fileno())
		if (path.read_bytes() if path.exists() else None) != expected_bytes:
			raise IdentityError("Metadata changed during the operation; retain the current files and reopen before retrying.")
		os.replace(temporary, path)
	finally:
		Path(temporary).unlink(missing_ok=True)


def initialize_identities(root, *, dry_run=False):
	root = Path(root).expanduser().resolve()
	def plan():
		original, files = load_index(root), observe_sources(root)
		index = original
		if index is None:
			index = IdentityIndex(str(uuid4()), ())
		known = index.by_path()
		if set(known) - set(files):
			raise IdentityError("Indexed note paths are missing; inspect identity status and reconcile explicitly before initialization.")
		notes = tuple(replace(known[path], source_hash=source.digest, file_key=source.file_key) if path in known
			else NoteIdentity(str(uuid4()), path, source.digest, file_key=source.file_key) for path, source in sorted(files.items()))
		updated = replace(index, notes=notes)
		action = "initialize" if original is None else "update" if original != updated else "unchanged"
		return updated, len(set(files) - set(known)), action
	if dry_run:
		index, added, action = plan()
	else:
		with identity_operation(root) as expected_bytes:
			index, added, action = plan()
			if load_index(root) != index:
				_write_index(root, index, expected_bytes)
	return {"action": action,
		"notebook_id": index.notebook_id, "note_count": len(index.notes), "new_notes": added, "dry_run": dry_run}


def check_note_write(root, note, expected_notebook_id):
	index = load_index(root)
	if index is None:
		if expected_notebook_id is not None:
			raise IdentityError("Identity index disappeared; restore it before saving this loaded note.")
		return None
	if expected_notebook_id is not None and index.notebook_id != expected_notebook_id:
		raise IdentityError("Notebook identity changed; reopen the notebook before saving.")
	path = _relative_path(note.source_path or f"{note.name}.md")
	current = index.by_path().get(path)
	if note.note_id is not None and (current is None or current.id != note.note_id):
		raise IdentityError("Note identity changed; reopen the notebook before saving.")
	if current is None and note._source_exists:
		raise IdentityError("This source has no registered identity; review identity reconciliation before saving.")
	return index


def record_saved_note(root, note, index, expected_bytes):
	path = _relative_path(note.source_path)
	known = index.by_path()
	root = Path(root)
	digest = hashlib.sha256((root / path).read_bytes()).hexdigest()
	identity = replace(known[path], source_hash=digest) if path in known else NoteIdentity(str(uuid4()), path, digest)
	known[path] = replace(identity, file_key=_file_key(_file_scope(root), (root / path).lstat()))
	updated = replace(index, notes=tuple(known.values()))
	_write_index(root, updated, expected_bytes)
	return updated


def reconcile_identity(root, old_path, new_path, *, dry_run=False):
	old_path, new_path = _relative_path(old_path), _relative_path(new_path)
	def plan():
		index = load_index(root)
		if index is None:
			raise IdentityError("Initialize identities before reconciliation.")
		files, known = _snapshot(root), index.by_path()
		if old_path not in known or old_path in files or new_path not in files or new_path in known:
			raise IdentityError("Reconciliation requires one missing indexed source and one existing unindexed destination.")
		old = known.pop(old_path)
		known[new_path] = replace(old, path=new_path, source_hash=files[new_path])
		return replace(index, notes=tuple(known.values())), old.source_hash == files[new_path], old.id
	if dry_run:
		index, matches, note_id = plan()
	else:
		with identity_operation(root) as expected_bytes:
			index, matches, note_id = plan()
			_write_index(root, index, expected_bytes)
	return {"from": old_path, "to": new_path, "note_id": note_id, "content_matches": matches, "dry_run": dry_run}


def fork_identities(root, *, dry_run=False):
	def plan():
		index = load_index(root)
		if index is None:
			raise IdentityError("Initialize identities before forking.")
		new = IdentityIndex(str(uuid4()), tuple(replace(note, id=str(uuid4())) for note in index.notes),
			tuple(replace(note, id=str(uuid4())) for note in index.tombstones))
		return index, new
	backup = None
	if dry_run:
		old, new = plan()
	else:
		with identity_operation(root) as expected_bytes:
			old, new = plan()
			fd, name = tempfile.mkstemp(prefix="metadata-before-fork-", suffix=".json", dir=Path(root) / ".prettynb")
			backup = Path(name)
			with os.fdopen(fd, "wb") as stream:
				stream.write((Path(root) / ".prettynb" / "metadata.json").read_bytes())
				stream.flush()
				os.fsync(stream.fileno())
			_write_index(root, new, expected_bytes)
	return {"old_notebook_id": old.notebook_id, "notebook_id": new.notebook_id,
		"note_count": len(new.notes), "backup": str(backup) if backup else None, "dry_run": dry_run}
