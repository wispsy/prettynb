import json
from pathlib import Path
import shutil

import pytest

from prettynb._internal import identities, journal
from prettynb.reconciliation import apply_reconciliation, plan_reconciliation


def write(root, path, text):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8", newline="")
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
    assert (moved.title, moved.aliases, moved.route) == ("Display title", ("Old alias", "old"), "/independent")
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


def test_directory_move_repairs_links_in_one_graph_and_previews_routes(tmp_path):
    root = tmp_path
    original = initialize(root, {
        "old/A.md": "From A to [[./B#Heading|keep label]]\r\nand [[../Root]]\r\n"
                   "[relative](../Root.md#part \"keep title\")\r\n"
                   "[ref]: ../Root.md#section\r\n",
        "old/B.md": "# Heading",
        "Root.md": "[[  old/A #heading\\|table label  ]]\r\n"
                   "`[[old/B]]`\r\n```\r\n[[old/B]]\r\n```\r\n"
                   "[exact](<old/B.md#Heading>)\r\n",
    })
    # Move the directory to a deeper level. Old relative links between its
    # notes keep their target while those pointing outside change.
    (root / "guides").mkdir()
    (root / "old").rename(root / "guides/new")
    plan = plan_reconciliation(root, config={"ROUTE_MODE": "hierarchical"})
    assert len(plan.replacements) == 5
    assert {(item.previous_route, item.proposed_route) for item in plan.route_mappings} == {
        ("/old/a", "/guides/new/a"), ("/old/b", "/guides/new/b"),
    }
    result = apply_reconciliation(plan)
    assert (root / "Root.md").read_bytes() == (
        b"[[  guides/new/A #heading\\|table label  ]]\r\n"
        b"`[[old/B]]`\r\n```\r\n[[old/B]]\r\n```\r\n"
        b"[exact](<guides/new/B.md#Heading>)\r\n"
    )
    assert (root / "guides/new/A.md").read_bytes() == (
        b"From A to [[./B#Heading|keep label]]\r\nand [[../../Root]]\r\n"
        b"[relative](../../Root.md#part \"keep title\")\r\n"
        b"[ref]: ../../Root.md#section\r\n"
    )
    current = identities.load_index(root)
    assert current.by_path()["guides/new/A.md"].id == original.by_path()["old/A.md"].id
    with identities.identity_operation(root, recovery=True):
        journal.recover(root, result["operation_id"], action="rollback")
    assert identities.load_index(root) == original
    assert (root / "guides/new/A.md").is_file()
    assert b"[[../Root]]" in (root / "guides/new/A.md").read_bytes()


def test_edited_links_resolved_in_both_contexts_are_reported(tmp_path):
    initialize(tmp_path, {
        "old/note.md": "Before",
        "old/target.md": "Old target",
        "new/target.md": "New target",
    })
    (tmp_path / "old/note.md").rename(tmp_path / "new/note.md")
    write(tmp_path, "new/note.md", "[[./target]]\n[link](target.md)\n")
    plan = plan_reconciliation(tmp_path, moves={"old/note.md": "new/note.md"})
    assert not plan.replacements
    assert [item.state for item in plan.diagnostics] == ["edited-link-context"] * 2
    apply_reconciliation(plan)
    assert (tmp_path / "new/note.md").read_text(encoding="utf-8") == "[[./target]]\n[link](target.md)\n"


def test_competing_editor_between_repairs_preserves_external_text(tmp_path, monkeypatch):
    initialize(tmp_path, {"old.md": "Move", "link.md": "[[old]]", "unrelated.md": "Before"})
    (tmp_path / "old.md").rename(tmp_path / "new.md")
    plan = plan_reconciliation(tmp_path)
    original_write = journal._write
    def compete(root, change, before, after):
        original_write(root, change, before, after)
        if change["path"] == "link.md":
            write(tmp_path, "unrelated.md", "External edit")
    monkeypatch.setattr(journal, "_write", compete)
    with pytest.raises(journal.JournalError, match="Sources changed"):
        apply_reconciliation(plan)
    operation, = journal.operations(tmp_path)
    assert operation["state"] == "failed"
    with identities.identity_operation(tmp_path, recovery=True):
        journal.recover(tmp_path, operation["id"], action="rollback")
    assert (tmp_path / "link.md").read_text(encoding="utf-8") == "[[old]]"
    assert (tmp_path / "unrelated.md").read_text(encoding="utf-8") == "External edit"


def test_refresh_and_explicit_reassignment_preserve_drafts(tmp_path, monkeypatch):
    from prettynb import Notebook

    monkeypatch.setattr(identities, "_file_key", lambda *args: None)
    index = initialize(tmp_path, {"before.md": "Original", "draft.md": "Saved"})
    (tmp_path / "before.md").rename(tmp_path / "after.md")
    write(tmp_path, "after.md", "Externally edited")
    notebook = Notebook(tmp_path)
    before_id = index.by_path()["before.md"].id
    provisional = notebook.notes["after"].note_id
    assert provisional != before_id
    draft = notebook.notes["draft"]
    draft.md_out = "Staged only"
    plan = notebook.plan_reconciliation(moves={"id:" + before_id: "after.md"},
        replace_ids={"after.md": provisional})
    assert {action.action for action in plan.actions} == {"restore", "displace"}
    notebook.apply_reconciliation(plan)
    assert notebook.notes["after"].note_id == before_id
    assert notebook.notes["draft"] is draft and draft.md_out == "Staged only"
    assert identities.load_index(tmp_path).tombstones[0].id == provisional


def test_cli_preview_token_requires_same_snapshot(tmp_path):
    from cli_runner import CliRunner
    from prettynb.cli import cli

    index = initialize(tmp_path, {"old.md": "Original"})
    metadata = (tmp_path / identities.METADATA).read_bytes()
    (tmp_path / "old.md").rename(tmp_path / "new.md")
    runner = CliRunner()
    command = ["--notebook", str(tmp_path), "identity", "reconcile"]
    preview = runner.invoke(cli, command)
    assert preview.exit_code == 0, preview.output
    report = json.loads(preview.output)
    assert report["dry_run"]
    assert (tmp_path / identities.METADATA).read_bytes() == metadata
    write(tmp_path, "other.md", "Later addition")
    stale = runner.invoke(cli, [*command, "--apply", "--expect", report["token"]])
    assert stale.exit_code != 0 and "token changed" in stale.output
    applied = runner.invoke(cli, [*command, "--apply"])
    assert applied.exit_code == 0, applied.output
    assert identities.load_index(tmp_path).by_path()["new.md"].id == index.notes[0].id


def test_reconcile_over_3000_notes_and_rehash_only_changed_sources(tmp_path, monkeypatch):
    from prettynb import Notebook

    count = 3204
    base = tmp_path / "old"
    for number in range(count):
        write(base, f"group-{number // 100:02d}/note-{number:04d}.md", f"Unique body {number}\n")
    write(tmp_path, "index.md", "[[old/group-00/note-0000]]\n[[old/group-32/note-3203]]\n")
    identities.initialize_identities(tmp_path)
    nb = Notebook(tmp_path, settings={"NOTE_NESTED": "all"})
    old_ids = {note.source_path: note.note_id for note in nb.notes.values()}
    (tmp_path / "new").mkdir()
    base.rename(tmp_path / "new/organized")
    nb.refresh()
    assert len(nb.notes) == count + 1
    assert len(nb.reconciliation_report["actions"]) == count
    assert len(nb.reconciliation_report["replacements"]) == 2
    assert all(
        note.note_id == old_ids[note.source_path.replace("new/organized/", "old/", 1)]
        for note in nb.notes.values()
    )
    assert (tmp_path / "index.md").read_text(encoding="utf-8").startswith("[[new/organized/")
    nb.refresh()  # Observe the inode created by the journal's atomic replacement.
    original_digest = identities.hashlib.file_digest
    rehashed = []
    def count_hashes(stream, algorithm):
        rehashed.append(Path(stream.name).name)
        return original_digest(stream, algorithm)
    monkeypatch.setattr(identities.hashlib, "file_digest", count_hashes)
    nb.refresh()
    assert rehashed == []
    write(tmp_path, "new/organized/group-32/note-3203.md", "External edit")
    nb.refresh()
    assert rehashed == ["note-3203.md"]
    assert [action["action"] for action in nb.reconciliation_report["actions"]] == ["edit"]


def test_unique_file_keys_reconcile_swaps_with_no_missing_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(identities, "_file_key", lambda scope, info: f"{info.st_ino:064x}")
    index = initialize(tmp_path, {
        "A.md": "Content A",
        "B.md": "Content B",
        "references.md": "[[A|first]] [[B|second]]",
    })
    staging = (tmp_path / "A.md").rename(tmp_path / "staging")
    (tmp_path / "B.md").rename(tmp_path / "A.md")
    staging.rename(tmp_path / "B.md")
    plan = plan_reconciliation(tmp_path)
    assert {(action.previous_path, action.path) for action in plan.actions} == {
        ("A.md", "B.md"), ("B.md", "A.md"),
    }
    apply_reconciliation(plan)
    current = identities.load_index(tmp_path).by_path()
    assert current["A.md"].id == index.by_path()["B.md"].id
    assert current["B.md"].id == index.by_path()["A.md"].id
    assert (tmp_path / "references.md").read_text(encoding="utf-8") == "[[B|first]] [[A|second]]"
