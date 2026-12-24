import json
from pathlib import Path
import shutil

import pytest

from prettynb._internal import identities, journal
from prettynb.reconciliation import apply_reconciliation, plan_reconciliation


def write(root, path, text):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8")
    return file


def initialize(root, notes):
    for path, text in notes.items():
        write(root, path, text)
    identities.initialize_identities(root)
    return identities.load_index(root)


def test_reconcile_legacy_moves_copies_and_edits(tmp_path):
    root = tmp_path
    index = initialize(root, {"old.md": "Original", "copy-source.md": "Copy", "edited.md": "Before"})
    metadata = root / identities.METADATA
    manifest = index.to_dict()
    manifest["version"] = 1
    del manifest["tombstones"]
    for note in manifest["notes"]:
        note.pop("file_key", None)
    manifest["notes"][2].update(title="Display title", aliases=["Old alias"], route="/independent")
    original = json.dumps(manifest).encode()
    metadata.write_bytes(original)
    (root / "nested").mkdir()
    (root / "old.md").rename(root / "nested/new.md")
    shutil.copyfile(root / "copy-source.md", root / "copy.md")
    write(root, "edited.md", "After")
    plan = plan_reconciliation(root)
    assert metadata.read_bytes() == original
    assert {action.path: action.action for action in plan.actions} == {
        "copy.md": "copy", "edited.md": "edit", "nested/new.md": "move",
    }
    result = apply_reconciliation(plan)
    assert result["operation_id"]
    installed = identities.load_index(root)
    moved = installed.by_path()["nested/new.md"]
    assert moved.id == index.by_path()["old.md"].id
    assert (moved.title, moved.aliases, moved.route) == ("Display title", ("Old alias",), "/independent")
    assert installed.notebook_id == index.notebook_id
    assert installed.by_path()["copy.md"].id != installed.by_path()["copy-source.md"].id
    assert json.loads(metadata.read_bytes())["version"] == 2
    assert not plan_reconciliation(root).changed_files


def test_ambiguous_content_has_no_automatic_winner(tmp_path, monkeypatch):
    monkeypatch.setattr(identities, "_file_key", lambda *args: None)
    index = initialize(tmp_path, {"original.md": "Same", "still-here.md": "Same"})
    (tmp_path / "original.md").rename(tmp_path / "candidate.md")
    write(tmp_path, "other.md", "Same")
    write(tmp_path, "unrelated.md", "Different")
    first = plan_reconciliation(tmp_path)
    assert first.conflicts[0].reason == "ambiguous-content"
    assert first.conflicts[0].paths == ("candidate.md", "original.md", "other.md")
    apply_reconciliation(first)
    applied = identities.load_index(tmp_path)
    assert set(applied.by_path()) == {"still-here.md", "unrelated.md"}
    assert applied.tombstones[0].id == index.by_path()["original.md"].id
    assert plan_reconciliation(tmp_path).conflicts == first.conflicts
    apply_reconciliation(plan_reconciliation(tmp_path, moves={"original.md": "candidate.md"}))
    assert identities.load_index(tmp_path).by_path()["candidate.md"].id == applied.tombstones[0].id
    assert not plan_reconciliation(tmp_path).conflicts


def test_restore_and_explicit_new_file(tmp_path):
    index = initialize(tmp_path, {"note.md": "Original"})
    (tmp_path / "note.md").unlink()
    apply_reconciliation(plan_reconciliation(tmp_path))
    assert identities.load_index(tmp_path).tombstones == index.notes
    write(tmp_path, "note.md", "Original")
    restore = plan_reconciliation(tmp_path)
    assert [action.action for action in restore.actions] == ["restore"]
    assert restore.actions[0].note_id == index.notes[0].id
    apply_reconciliation(restore)
    assert not identities.load_index(tmp_path).tombstones
    (tmp_path / "note.md").unlink()
    apply_reconciliation(plan_reconciliation(tmp_path))
    write(tmp_path, "note.md", "Original")
    apply_reconciliation(plan_reconciliation(tmp_path, new_paths=["note.md"]))
    final = identities.load_index(tmp_path)
    assert final.notes[0].id != index.notes[0].id
    assert final.tombstones[0].id == index.notes[0].id


def test_edited_move_uses_unique_file_key(tmp_path, monkeypatch):
    monkeypatch.setattr(identities, "_file_key", lambda scope, info: f"{info.st_ino:064x}")
    index = initialize(tmp_path, {"Before.md": "Before"})
    (tmp_path / "Before.md").rename(tmp_path / "before.md")
    write(tmp_path, "before.md", "Edited")
    plan = plan_reconciliation(tmp_path)
    assert [(item.action, item.evidence, item.content_matches) for item in plan.actions] == [
        ("move", "file-key", False),
    ]
    apply_reconciliation(plan)
    assert identities.load_index(tmp_path).by_path()["before.md"].id == index.notes[0].id


def test_similar_name_without_evidence_remains_independent(tmp_path, monkeypatch):
    monkeypatch.setattr(identities, "_file_key", lambda *args: None)
    index = initialize(tmp_path, {"Hello.md": "Before"})
    (tmp_path / "Hello.md").unlink()
    write(tmp_path, "hello.md", "After")
    plan = plan_reconciliation(tmp_path)
    assert {item.action for item in plan.actions} == {"add", "remove"}
    apply_reconciliation(plan)
    assert identities.load_index(tmp_path).tombstones == index.notes


def test_stale_plan_does_not_write_and_interruption_is_recoverable(tmp_path, monkeypatch):
    index = initialize(tmp_path, {"old.md": "Original"})
    (tmp_path / "old.md").rename(tmp_path / "new.md")
    preview = plan_reconciliation(tmp_path)
    write(tmp_path, "unrelated.md", "Another editor")
    with pytest.raises(identities.IdentityError, match="stale"):
        apply_reconciliation(preview)
    assert not (tmp_path / ".prettynb/operations").exists()
    with monkeypatch.context() as patch:
        def fail(*args):
            raise OSError("interrupted")
        patch.setattr(journal, "_write", fail)
        with pytest.raises(journal.JournalError, match="interrupted"):
            apply_reconciliation(plan_reconciliation(tmp_path))
    assert identities.load_index(tmp_path) == index
    operation, = journal.operations(tmp_path)
    assert operation["kind"] == "reconcile"
    with identities.identity_operation(tmp_path, recovery=True):
        journal.recover(tmp_path, operation["id"])
    assert identities.load_index(tmp_path).by_path()["new.md"].id == index.notes[0].id


def test_symlinks_are_excluded_from_reconciliation(tmp_path):
    index = initialize(tmp_path, {"old.md": "Original"})
    target = (tmp_path / "old.md").rename(tmp_path / "new.md")
    try:
        (tmp_path / "old.md").symlink_to(target)
    except OSError:
        pytest.skip("Symlink creation is unavailable")
    plan = plan_reconciliation(tmp_path)
    assert plan.conflicts[0].reason == "symlink"
    apply_reconciliation(plan)
    assert identities.load_index(tmp_path).by_path()["new.md"].id == index.notes[0].id
    assert Path(target).read_text(encoding="utf-8") == "Original"
