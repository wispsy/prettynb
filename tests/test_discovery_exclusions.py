import pytest

from prettynb import Notebook
from prettynb.settings import NotebookSettings, SettingsError


def test_excluded_files_and_directories_are_never_loaded_or_read_by_graph(tmp_path):
    (tmp_path / "tuts").mkdir()
    (tmp_path / "tuts/broken.md").write_bytes(b"\xff")
    (tmp_path / "skip.md").write_bytes(b"\xff")
    (tmp_path / "tuts-other").mkdir()
    (tmp_path / "tuts-other/keep.md").write_text("Kept")
    (tmp_path / "note.md").write_text("#public\n[[tuts-other/keep]]")
    notebook = Notebook(tmp_path, settings={"NOTE_NESTED": "all", "NOTE_EXCLUDE": ["tuts", "skip.md"]}, settings_file="off")
    assert set(notebook.notes) == {"note", "tuts-other/keep"}
    assert set(notebook.graph_index().texts) == {"note.md", "tuts-other/keep.md"}
    assert "href='/tuts-other-keep'" in notebook.convert_to_html(notebook.notes["note"])


@pytest.mark.parametrize("value", ["tuts", ["../outside"], ["/absolute"], ["a/"], ["a//b"], ["."], [False], ["a\\b"], ["a\x00b"]])
def test_invalid_exclusions_are_rejected(value):
    with pytest.raises(SettingsError):
        NotebookSettings.from_dict({"NOTE_EXCLUDE": value})


def test_exclusions_accept_json_environment_and_preserve_typed_defaults(tmp_path, monkeypatch):
    (tmp_path / "skip.md").write_text("Ignored")
    monkeypatch.setenv("NOTE_EXCLUDE", '["skip.md"]')
    notebook = Notebook(tmp_path, settings_file="off")
    assert notebook.notes == {}
    assert notebook.settings.note_exclude == ["skip.md"]
    assert NotebookSettings().note_exclude == []
    monkeypatch.setenv("NOTE_EXCLUDE", "invalid JSON")
    with pytest.raises(SettingsError, match="NOTE_EXCLUDE must be JSON"):
        Notebook(tmp_path, settings_file="off")
