"""The public API uses one namespace without initializing notebook state."""

import importlib
import pickle

import pytest

import prettynb


def test_public_exports_have_canonical_identity():
    from prettynb.models.note import Note
    from prettynb.models.notebook import Notebook

    assert prettynb.Note is Note
    assert prettynb.Notebook is Notebook
    assert pickle.loads(pickle.dumps(Note)) is Note
    assert Note.__module__ == "prettynb.models.note"


@pytest.mark.parametrize("name", ["pnbp", "pretty_notebook"])
def test_legacy_namespaces_are_not_installed(name):
    assert importlib.util.find_spec(name) is None


def test_import_does_not_initialize_a_notebook(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTE_PATH", str(tmp_path))
    importlib.reload(prettynb)
    assert list(tmp_path.iterdir()) == []
