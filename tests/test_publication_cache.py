import json

import pytest

from prettynb._internal import publication_cache as cache


@pytest.mark.parametrize("raw", [b"bad json", b"[]", b'{"version":2,"entries":[]}',
    b'{"version":1,"entries":[["bad","html","bad"]]}',
    b'{"version":1,"entries":[["' + b"0" * 64 + b'","html","bad"]]}'])
def test_invalid_derived_cache_is_ignored(tmp_path, raw):
    state = tmp_path / ".prettynb"
    state.mkdir()
    (state / "render-cache.json").write_bytes(raw)
    assert not cache.RenderCache.read(tmp_path).entries


def test_cache_enforces_byte_and_entry_bounds_and_recent_use(tmp_path, monkeypatch):
    monkeypatch.setattr(cache, "MAX_ENTRIES", 2)
    monkeypatch.setattr(cache, "MAX_BYTES", 1024)
    derived = cache.RenderCache()
    keys = [str(index) * 64 for index in range(3)]
    for key in keys[:2]:
        derived.put(key, "small")
    assert derived.get(keys[0]) == "small"
    derived.put(keys[2], "small")
    assert derived.get(keys[1]) is None
    derived.put("f" * 64, "x" * 1024)
    assert derived.get("f" * 64) is None
    (tmp_path / ".prettynb").mkdir()
    derived.write(tmp_path)
    assert set(cache.RenderCache.read(tmp_path).entries) == {keys[0], keys[2]}


def test_oversized_and_symlinked_cache_is_ignored(tmp_path, monkeypatch):
    state = tmp_path / ".prettynb"
    state.mkdir()
    path = state / "render-cache.json"
    monkeypatch.setattr(cache, "MAX_BYTES", 100)
    path.write_bytes(b" " * 101)
    assert not cache.RenderCache.read(tmp_path).entries
    path.unlink()
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"version": 1, "entries": []}))
    path.symlink_to(outside)
    derived = cache.RenderCache.read(tmp_path)
    derived.put("0" * 64, "content")
    before = outside.read_bytes()
    derived.write(tmp_path)
    assert outside.read_bytes() == before
    assert path.is_symlink()


def test_optional_cache_write_failure_does_not_fail_publication(tmp_path, monkeypatch):
    (tmp_path / ".prettynb").mkdir()
    derived = cache.RenderCache()
    derived.put("0" * 64, "content")
    def fail(*args):
        raise OSError("disk full")
    monkeypatch.setattr(cache.os, "replace", fail)
    derived.write(tmp_path)
    assert not list((tmp_path / ".prettynb").iterdir())
