"""Explicit, resumable checked publication against a session-capable server."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from types import SimpleNamespace
from uuid import uuid4

from prettynb._internal import http, publication_plan as plans, publication_state as state
from prettynb._internal.publication_execute import _validate_local

_ENDPOINT = "/api/publishing/sessions"


def _entries(plan):
    pairs = []
    for page in plan.pages:
        if page.action == "preserve":
            continue
        action = {"create": "put", "update": "put", "unchanged": "check", "delete": "delete"}[page.action]
        entry = {"kind": "page", "action": action, "name": page.name[:-5], "etag": page.expected_etag,
                 "identity": page.remote_id, "revision": page.remote_revision, "current_hash": page.remote_hash,
                 "digest": None, "source_hash": None, "renderer_fingerprint": None, "title": None,
                 "aliases": [], "previous_name": None, "restore": False}
        if action == "put":
            entry.update(digest=page.rendered_hash, source_hash=page.source_hash,
                         renderer_fingerprint=page.renderer_fingerprint, title=page.title, aliases=list(page.aliases))
        pairs.append((entry, page))
    for picture in plan.images:
        entry = {"kind": "image", "action": "check" if picture.action == "unchanged" else "put",
                 "name": picture.name, "etag": picture.expected_etag, "current_hash": picture.remote_hash,
                 "digest": picture.source_hash, "identity": None, "revision": None, "source_hash": None,
                 "renderer_fingerprint": None, "title": None, "aliases": [], "previous_name": None, "restore": False}
        pairs.append((entry, picture))
    return pairs


def _manifest_hash(pairs):
    return plans.digest(json.dumps([entry for entry, _ in pairs], sort_keys=True, separators=(",", ":")).encode())


class PublicationSession:
    """Begin a reviewed plan, stage its content, then explicitly commit or abort."""

    def __init__(self, notebook, session_id=None):
        self.notebook = notebook
        self.id = str(uuid4()) if session_id is None else session_id
        if not plans._uuid(self.id):
            raise ValueError("Use a canonical publishing session UUID.")
        self.target = plans.api_target(notebook)

    @property
    def _journal(self):
        directory = Path(self.notebook.NOTE_PATH) / ".prettynb" / "publishing"
        path = directory / (self.id + ".json")
        if path.is_symlink() or directory.is_symlink() or directory.parent.is_symlink():
            raise ValueError("Publishing session records must not use symlinks.")
        return path

    def _negotiate(self):
        if plans.negotiate(self.notebook, "checked").get("publishing_sessions") != "session-1":
            raise ValueError("The server does not support transactional publishing sessions.")

    def _request(self, method, suffix="", *, collection=False, **kwargs):
        if plans.api_target(self.notebook) != self.target:
            raise ValueError("The publishing session target changed.")
        path = _ENDPOINT if collection else f"{_ENDPOINT}/{self.id}{suffix}"
        return self.notebook._api_request(method, path, headers=self.notebook.get_headers(), **kwargs).json()

    def _read_journal(self):
        path = self._journal
        if not path.exists():
            return None
        with path.open("rb") as stream:
            raw = stream.read(state.MAX_STATE_BYTES + 1)
        if len(raw) > state.MAX_STATE_BYTES:
            raise ValueError("Publishing session record exceeds the local size limit.")
        record = json.loads(raw)
        if record["target"] != self.target or record["notebook_id"] != self.notebook.notebook_id:
            raise ValueError("Publishing session record belongs to a different notebook or target.")
        return record

    def _save_journal(self, record):
        path = self._journal
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        raw = json.dumps(record, ensure_ascii=False).encode()
        if len(raw) > state.MAX_STATE_BYTES:
            raise ValueError("Publishing session record exceeds the local size limit.")
        temporary = None
        try:
            with NamedTemporaryFile(dir=path.parent, prefix=".session-", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _validate_status(self, result, record=None):
        if (not isinstance(result, dict) or result.get("id") != self.id
            or result.get("state") not in {"open", "committed", "aborted"}
            or not plans._uuid(result.get("notebook_id"))
            or not isinstance(result.get("manifest_hash"), str)
            or not plans.DIGEST.fullmatch(result["manifest_hash"])):
            raise ValueError("Invalid server publishing session status.")
        if record and (result["notebook_id"] != record["server_notebook_id"]
                       or result["manifest_hash"] != record["manifest_hash"]):
            raise ValueError("The server session does not match the reviewed local manifest.")
        return result

    def begin(self, plan, *, plan_options=None):
        self._negotiate()
        _validate_local(self.notebook, plan)
        _, checkpoint = state.read(plan.root)
        if checkpoint != plan.checkpoint_hash:
            raise ValueError("Sync receipts changed after planning; review a fresh plan.")
        pairs = _entries(plan)
        if not pairs or not any(entry["action"] != "check" for entry, _ in pairs):
            raise ValueError("The reviewed plan has no changes to publish.")
        record = {"target": self.target, "notebook_id": self.notebook.notebook_id,
                  "server_notebook_id": plan.server_notebook_id, "manifest_hash": _manifest_hash(pairs),
                  "checkpoint": checkpoint, "options": dict(plan_options or {}),
                  "entries": [{"kind": entry["kind"], "action": entry["action"], "name": action.name,
                               "digest": entry["digest"], "source_hash": action.source_hash,
                               **({"rendered_hash": action.rendered_hash, "renderer_fingerprint": action.renderer_fingerprint,
                                   "source_path": action.source_path} if entry["kind"] == "page" else {})}
                              for entry, action in pairs]}
        previous = self._read_journal()
        if previous is not None and previous != record:
            raise ValueError("The session ID is already bound to another local manifest.")
        self._save_journal(record)
        payload = {"id": self.id, "notebook_id": plan.server_notebook_id, "entries": [entry for entry, _ in pairs]}
        return self._validate_status(self._request(http.post, collection=True, json=payload), record)

    def status(self):
        return self._validate_status(self._request(http.get), self._read_journal())

    def stage(self, plan=None):
        record = self._read_journal()
        if record is None:
            raise ValueError("Open the session from the notebook that reviewed the manifest.")
        status = self.status()
        if status["state"] != "open":
            return status
        if plan is None:
            plan = self.notebook.prepare_publication(**record["options"])
        _validate_local(self.notebook, plan)
        pairs = _entries(plan)
        if _manifest_hash(pairs) != record["manifest_hash"]:
            raise ValueError("The notebook or remote inventory changed since the session began.")
        pending = status.get("pending")
        if (not isinstance(pending, list)
            or any(type(number) is not int or not 0 <= number < len(pairs) for number in pending)
            or len(set(pending)) != len(pending)):
            raise ValueError("Invalid pending publication entries.")
        for position in pending:
            entry, action = pairs[position]
            if entry["action"] != "put":
                raise ValueError("The server requested an unexpected upload.")
            if entry["kind"] == "page":
                reply = self._request(http.put, f"/pages/{position}", json={"content": action.content})
            else:
                reply = self._request(http.put, f"/images/{position}",
                                      files={"file": (action.name, action.content, action.content_type)})
            if reply != {"position": position, "digest": entry["digest"]}:
                raise ValueError("Invalid staged upload receipt.")
        return self.status()

    def commit(self):
        record = self._read_journal()
        result = self._validate_status(self._request(http.post, "/commit"), record)
        if result["state"] != "committed":
            raise ValueError("The server did not return a committed publishing receipt.")
        if record:
            self._record_receipts(record, result)
        return result

    def _record_receipts(self, record, result):
        rows = result.get("receipt", {}).get("entries")
        if not isinstance(rows, list) or len(rows) != len(record["entries"]):
            raise ValueError("The committed receipt is incomplete.")
        receipts = []
        for position, (entry, row) in enumerate(zip(record["entries"], rows, strict=True)):
            page = entry["kind"] == "page"
            name = entry["name"][:-5] if page else entry["name"]
            if (not isinstance(row, dict) or row.get("position") != position or row.get("name") != name
                or row.get("kind") != entry["kind"] or row.get("digest") != entry["digest"]):
                raise ValueError("The committed receipt differs from the reviewed manifest.")
            action = SimpleNamespace(**entry)
            if entry["action"] == "delete":
                if row.get("deleted") is not True:
                    raise ValueError("The server did not confirm the reviewed prune.")
                receipts.append(("delete", action, None))
            else:
                etag = row.get("etag")
                if not isinstance(etag, str) or not plans.ETAG.fullmatch(etag):
                    raise ValueError("The server did not return a strong committed ETag.")
                receipts.append(("pages" if page else "images", action, etag))
        binding = SimpleNamespace(root=self.notebook.NOTE_PATH, target=self.target,
                                  notebook_id=record["notebook_id"], server_notebook_id=record["server_notebook_id"])
        state.record_many(binding, receipts, checkpoint=record["checkpoint"])

    def abort(self):
        return self._validate_status(self._request(http.delete), self._read_journal())
