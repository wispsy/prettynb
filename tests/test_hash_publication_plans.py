import json
import os
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest
from prettynb._internal import http

from prettynb import Notebook
from prettynb._internal import publication_plan as plans

SERVER_ID = "a02a9862-f303-41b8-baa0-ef6c1eb04e3f"
NOTE_ID = "71630f18-f7b5-41eb-92df-2ad5a92b61cc"


class Response:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise http.HTTPError(f"HTTP {self.status_code}", response=self)


class Remote:
    def __init__(self, monkeypatch):
        self.capabilities = {"protocol": "revision-1", "content_hashes": True,
                             "checked_publications": True, "checked_images": True, "single_notebook": True}
        self.status = 200
        self.pages, self.images, self.calls = [], [], []
        self.routes = {"valid": True, "conflicts": []}
        monkeypatch.setattr(http, "get", self.get)
        monkeypatch.setattr(http, "post", self.post)

    def get(self, url, **kwargs):
        self.calls.append(("get", url, kwargs))
        if url.endswith("/api/publishing/capabilities"):
            return Response(self.capabilities, self.status)
        if url.endswith("/api/publishing/inventory"):
            return Response({"notebook_id": SERVER_ID, "pages": self.pages, "images": self.images})
        if url.endswith(("/api/publishments", "/api/images")):
            return Response([])
        raise AssertionError(f"Unexpected GET: {url}")

    def post(self, url, **kwargs):
        self.calls.append(("post", url, kwargs))
        assert url.endswith("/api/routes/preview")
        return Response(self.routes)

    def matching(self, page):
        return {"pub_name": page.name, "etag": '"revision-1"', "revision": 1,
                "id": NOTE_ID, "notebook_id": SERVER_ID, "title": page.title, "aliases": list(page.aliases),
                "source_hash": page.source_hash, "rendered_hash": page.rendered_hash,
                "renderer_fingerprint": page.renderer_fingerprint}


@pytest.fixture
def local(tmp_path):
    root, images = tmp_path / "notes", tmp_path / "images"
    root.mkdir()
    images.mkdir()
    (root / "note.md").write_bytes(b"#public\r\nHello.\r\n")
    return Notebook(root, settings={"API_BASE": "https://publish.example", "IMG_PATH": str(images)}, settings_file="off")


@pytest.fixture
def remote(monkeypatch):
    return Remote(monkeypatch)


def test_plan_hashes_exact_bytes_and_is_immutable_redacted_and_read_only(local, remote):
    root = Path(local.NOTE_PATH)
    before = {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    local.API_TOKEN = "test-only-private-token"
    plan = local.prepare_publication()
    page, = plan.pages
    assert page.action == "create" and page.expected_etag is None
    assert page.source_hash == plans.digest(b"#public\r\nHello.\r\n")
    assert page.rendered_hash == plans.digest(page.content.encode())
    assert plan.server_notebook_id == SERVER_ID and plan.notebook_id is None
    assert plan.root == str(root) and plan.target == local.API_BASE
    assert not (root / ".prettynb").exists()
    assert before == {path.relative_to(root).as_posix(): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    serialized = json.dumps(plan.preview())
    assert "private-token" not in serialized and "Hello." not in serialized
    assert "private-token" not in repr(plan)
    with pytest.raises(FrozenInstanceError):
        plan.target = "https://other.example"
    assert all(call[2]["timeout"] == local.REQUEST_TIMEOUT for call in remote.calls)
    assert {call[1].rsplit("/", 1)[-1] for call in remote.calls} == {"capabilities", "inventory", "preview"}


def test_changed_bytes_with_equal_timestamp_update_and_identical_newer_bytes_skip(local, remote):
    remote.pages = [remote.matching(local.prepare_publication().pages[0])]
    path = Path(local.NOTE_PATH) / "note.md"
    stamp = path.stat().st_mtime
    os.utime(path, (stamp + 1000, stamp + 1000))
    assert local.prepare_publication().pages[0].action == "unchanged"
    path.write_bytes(b"#public\r\nChanged.\r\n")
    os.utime(path, (stamp, stamp))
    changed = local.prepare_publication().pages[0]
    assert changed.action == "update" and changed.expected_etag == '"revision-1"'


def test_renderer_settings_actual_html_and_link_changes_regenerate(local, remote):
    original = local.prepare_publication().pages[0]
    remote.pages = [remote.matching(original)]
    local.config["HIDE_COMMIT_TAG"] = True
    changed = local.prepare_publication().pages[0]
    assert changed.action == "update" and changed.renderer_fingerprint != original.renderer_fingerprint
    local.config.pop("HIDE_COMMIT_TAG")
    remote.pages[0]["rendered_hash"] = "0" * 64
    assert local.prepare_publication().pages[0].action == "update"
    root = Path(local.NOTE_PATH)
    (root / "note.md").write_text("#public\n[[target]]\n")
    original = local.prepare_publication().pages[0]
    remote.pages = [remote.matching(original)]
    (root / "target.md").write_text("#public\nTarget")
    page = next(page for page in local.prepare_publication().pages if page.name == "note.html")
    assert page.action == "update" and page.source_hash == original.source_hash
    assert page.rendered_hash != original.rendered_hash


def test_images_compare_exact_bytes_and_explicit_refresh(local, remote):
    (Path(local.NOTE_PATH) / "note.md").write_text("#public\n![[photo.png]]")
    data = b"\x89PNG\r\n\x1a\nFirst"
    path = Path(local.IMG_PATH) / "photo.png"
    path.write_bytes(data)
    image, = local.prepare_publication().images
    remote.images = [{"name": "photo.png", "source_hash": image.source_hash, "etag": f'"sha256-{image.source_hash}"'}]
    assert local.prepare_publication().images[0].action == "unchanged"
    assert local.prepare_publication(refresh_images=True).images[0].action == "update"
    stamp = path.stat().st_mtime
    path.write_bytes(data + b"Changed")
    os.utime(path, (stamp, stamp))
    assert local.prepare_publication().images[0].action == "update"
    path.write_bytes(b"not a png")
    with pytest.raises(ValueError, match="valid images"):
        local.prepare_publication()


def test_preservation_pruning_legacy_and_semantic_collisions_are_explicit(local, remote):
    page = local.prepare_publication().pages[0]
    remote.pages = [remote.matching(page), {"pub_name": "legacy.html", "etag": None}]
    assert local.prepare_publication().pages[-1].action == "preserve"
    assert local.prepare_publication(prune=True).pages[-1].action == "conflict"
    remote.pages[-1] = remote.matching(page) | {"pub_name": "extra.html"}
    assert local.prepare_publication(prune=True).pages[-1].action == "delete"
    remote.routes = {"valid": False, "conflicts": [{"name": "note", "detail": "collision"}]}
    assert local.prepare_publication().pages[0].action == "conflict"
    remote.routes = {"valid": True, "conflicts": []}
    remote.pages = [{"pub_name": "note.html", "etag": None}]
    assert local.prepare_publication().pages[0].action == "conflict"


def test_only_a_capabilities_404_allows_automatic_legacy_fallback(local, remote):
    remote.status = 404
    assert local.prepare_publication(mode="auto") is None
    assert local.publication_plan()["mode"] == "legacy-0.9"
    with pytest.raises(http.HTTPError):
        local.prepare_publication(mode="checked")
    for status in (403, 500):
        remote.status = status
        with pytest.raises(http.HTTPError):
            local.publication_plan()
    remote.calls.clear()
    assert local.prepare_publication(mode="legacy") is None and remote.calls == []


@pytest.mark.parametrize("value", [None, {}, {"protocol": "revision-2"}])
def test_malformed_capabilities_never_downgrade(local, remote, value):
    remote.capabilities = value
    with pytest.raises(ValueError, match="contract"):
        local.prepare_publication()


@pytest.mark.parametrize("change", [
    {"etag": 'W/"weak"'}, {"source_hash": "invalid"}, {"rendered_hash": None},
    {"revision": True}, {"id": "bad"}, {"notebook_id": "bad"}, {"aliases": ["/api"]},
    {"pub_name": "../escape.html"},
])
def test_untrusted_inventory_records_fail_before_mutation(local, remote, change):
    page = local.prepare_publication().pages[0]
    remote.pages = [remote.matching(page) | change]
    with pytest.raises(ValueError):
        local.prepare_publication()


def test_duplicate_and_invalid_image_records_fail_closed(local, remote):
    page = local.prepare_publication().pages[0]
    remote.pages = [remote.matching(page)] * 2
    with pytest.raises(ValueError, match="Duplicate"):
        local.prepare_publication()
    remote.pages = []
    remote.images = [{"name": "photo.png", "source_hash": "0" * 64, "etag": '"mismatch"'}]
    with pytest.raises(ValueError, match="Image ETag"):
        local.prepare_publication()


def test_changes_during_rendering_invalidate_the_snapshot(local, remote, monkeypatch):
    original = local.convert_to_html
    def edit_during_render(note):
        content = original(note)
        (Path(local.NOTE_PATH) / "note.md").write_text("#public\nExternal edit")
        return content
    monkeypatch.setattr(local, "convert_to_html", edit_during_render)
    with pytest.raises(ValueError, match="source changed"):
        local.prepare_publication()


def test_pending_edits_bad_targets_and_limits_are_redacted_and_fail_early(local, remote):
    local.notes["note"].md_out = "Unsaved"
    with pytest.raises(RuntimeError, match="unsaved"):
        local.prepare_publication()
    assert remote.calls == []
    local.notes["note"].md_out = None
    local.API_BASE = "https://user:private-password@publish.example"
    with pytest.raises(ValueError) as error:
        local.prepare_publication()
    assert "private-password" not in str(error.value) and remote.calls == []
    local.API_BASE = "https://publish.example"
    for limit in (0, 201, True):
        with pytest.raises(ValueError, match="limit"):
            local.publication_plan(limit=limit)
    with pytest.raises(ValueError, match="mode"):
        local.prepare_publication(mode="unsupported")


def test_json_preview_is_bounded(local, remote):
    (Path(local.NOTE_PATH) / "second.md").write_text("#public\nSecond")
    preview = local.publication_plan(limit=1)
    assert len(preview["pages"]) == 1 and preview["page_count"] == 2 and preview["truncated"]


@pytest.mark.parametrize("backend", ["typed", "python-markdown"])
def test_linked_publications_share_one_graph_and_later_batches_refresh(local, remote, monkeypatch, backend):
    local.config["MARKDOWN_BACKEND"] = backend
    root = Path(local.NOTE_PATH)
    for name in ("first", "second", "third"):
        (root / f"{name}.md").write_text("#public\n[[target]]")
    original = local.graph_index
    graphs = []
    def graph_index():
        result = original()
        graphs.append(result)
        return result
    monkeypatch.setattr(local, "graph_index", graph_index)
    before = local.prepare_publication()
    assert len(graphs) == 1
    assert all("href=" not in page.content for page in before.pages)
    (root / "target.md").write_text("#public\nTarget")
    after = local.prepare_publication()
    assert len(graphs) == 2
    assert all("href='/target'" in page.content for page in after.pages if page.name in {"first.html", "second.html", "third.html"})
    assert graphs[0] is not graphs[1]
    assert all(note.md_out is None for note in local.notes.values())


def test_failed_batch_does_not_leak_a_stale_graph(local, remote, monkeypatch):
    root = Path(local.NOTE_PATH)
    (root / "note.md").write_text("#public\n[[target]]")
    convert = local.convert_to_html
    def fail_after_render(note):
        convert(note)
        raise ValueError("render failed")
    monkeypatch.setattr(local, "convert_to_html", fail_after_render)
    with pytest.raises(ValueError, match="render failed"):
        local.prepare_publication()
    monkeypatch.setattr(local, "convert_to_html", convert)
    (root / "target.md").write_text("#public\nTarget")
    local.reload()
    assert "href='/target'" in local.convert_to_html(local.notes["note"])


def test_typed_batch_without_cross_note_links_does_not_build_graph(local, remote, monkeypatch):
    def unexpected():
        raise AssertionError("No graph needed for plain text or local headings")
    monkeypatch.setattr(local, "graph_index", unexpected)
    (Path(local.NOTE_PATH) / "note.md").write_text("#public\n# Heading\n[[#Heading]]")
    assert "href='#heading'" in local.prepare_publication().pages[0].content


def test_checked_planning_reuses_loaded_notes_without_reparsing(local, remote, monkeypatch):
    original = local.notes["note"]
    def unexpected(*args, **kwargs):
        raise AssertionError("Unchanged parsed sources should be reused")
    monkeypatch.setattr(local, "open_md", unexpected)
    local.prepare_publication()
    local.publication_plan()
    assert local.notes["note"] is original


@pytest.mark.parametrize("change", ["add", "remove", "edit", "identity", "discovery"])
def test_checked_planning_refreshes_changed_notebook_state(local, remote, monkeypatch, change):
    root = Path(local.NOTE_PATH)
    if change == "add":
        (root / "second.md").write_text("#public\nSecond")
    elif change == "remove":
        (root / "note.md").unlink()
    elif change == "edit":
        path = root / "note.md"
        stamp = path.stat()
        path.write_text("#public\nChanged")
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    elif change == "identity":
        from prettynb._internal.identities import initialize_identities
        initialize_identities(root)
    else:
        (root / "nested").mkdir()
        (root / "nested/second.md").write_text("#public\nSecond")
        local.config["NOTE_NESTED"] = "all"
    original = local.open_md
    calls = []
    def reload(*args, **kwargs):
        calls.append(True)
        return original(*args, **kwargs)
    monkeypatch.setattr(local, "open_md", reload)
    plan = local.prepare_publication()
    assert len(calls) == 1
    if change in {"add", "discovery"}:
        assert len(plan.pages) == 2
    elif change == "remove":
        assert plan.pages == ()
    elif change == "edit":
        assert "Changed" in plan.pages[0].content
    else:
        assert plan.notebook_id is not None


@pytest.mark.parametrize("change", ["add", "remove", "identity"])
def test_progress_callback_mutations_invalidate_planning(local, remote, change):
    root = Path(local.NOTE_PATH)
    events = []
    def progress(phase, completed, total):
        events.append((phase, completed, total))
        if phase == "rendering" and completed == total:
            if change == "add":
                (root / "new.md").write_text("#public\nNew")
            elif change == "remove":
                (root / "note.md").unlink()
            else:
                from prettynb._internal.identities import initialize_identities
                initialize_identities(root)
    with pytest.raises(ValueError, match="changed"):
        local.prepare_publication(progress=progress)
    assert ("rendering", 0, 1) in events and ("rendering", 1, 1) in events
    assert not any(phase == "complete" for phase, _, _ in events)


@pytest.mark.parametrize("backend", ["typed", "python-markdown"])
def test_render_cache_reuses_pages_and_ignores_unrelated_body_edits(local, remote, monkeypatch, backend):
    root = Path(local.NOTE_PATH)
    (root / "note.md").write_text("#public\n[[target]]")
    (root / "target.md").write_text("#public\nTarget")
    (root / "private.md").write_text("Private")
    local.config["MARKDOWN_BACKEND"] = backend
    convert = local.convert_to_html
    rendered = []
    def render(note):
        rendered.append(note.name)
        return convert(note)
    monkeypatch.setattr(local, "convert_to_html", render)
    original = local.prepare_publication()
    assert set(rendered) == {"note", "target"}
    rendered.clear()
    assert local.prepare_publication().pages == original.pages
    assert rendered == []
    (root / "target.md").write_text("#public\nChanged body")
    local.prepare_publication()
    assert rendered == ["target"]
    rendered.clear()
    (root / "private.md").write_text("Different private body")
    local.prepare_publication()
    assert rendered == []
    assert not (root / ".prettynb").exists()


@pytest.mark.parametrize("change", ["missing", "removed", "ambiguous", "public", "alias", "route"])
def test_render_cache_invalidates_link_resolution_dependencies(local, remote, monkeypatch, change):
    root = Path(local.NOTE_PATH)
    target = root / "target.md"
    (root / "note.md").write_text("#public\n[[target]]")
    if change == "ambiguous":
        target = root / "a/target.md"
        target.parent.mkdir()
        local.config["NOTE_NESTED"] = "all"
    if change != "missing":
        target.write_text("Private" if change == "public" else "#public\nTarget")
    if change == "public":
        local.PUB_LNK_ONLY = True
    if change == "alias":
        target.rename(root / "destination.md")
        local.initialize_identities()
        metadata = root / ".prettynb/metadata.json"
        data = json.loads(metadata.read_text())
        next(item for item in data["notes"] if item["path"] == "destination.md")["aliases"] = ["target"]
        metadata.write_text(json.dumps(data))
    before = next(page for page in local.prepare_publication().pages if page.name == "note.html")
    if change in {"missing", "public"}:
        target.write_text("#public\nTarget")
    elif change == "removed":
        target.unlink()
    elif change == "ambiguous":
        (root / "b").mkdir()
        (root / "b/target.md").write_text("#public\nAnother")
    elif change == "alias":
        next(item for item in data["notes"] if item["path"] == "destination.md")["aliases"] = []
        metadata.write_text(json.dumps(data))
    else:
        local.config["PUBLICATION_ROUTES"] = {"target.md": "/new-target"}
    after = next(page for page in local.prepare_publication().pages if page.name == "note.html")
    assert before.source_hash == after.source_hash
    assert before.content != after.content


def test_cache_does_not_validate_routes_for_hidden_private_targets(local, remote):
    root = Path(local.NOTE_PATH)
    (root / "note.md").write_text("#public\n[[研究]]")
    (root / "研究.md").write_text("Private")
    local.PUB_LNK_ONLY = True
    assert "href=" not in local.prepare_publication().pages[0].content


def test_route_diagnostics_preserve_reason_redact_credentials_and_remove_controls(local, remote):
    local.API_TOKEN = 'private-test-token'
    remote.routes = {'valid': False, 'conflicts': [{'name': 'note', 'detail': 'Owned by /old\n\x1b[31m private-test-token'}]}
    page = local.prepare_publication().pages[0]
    assert 'Owned by /old' in page.detail and '<redacted>' in page.detail
    assert 'private-test-token' not in page.detail and '\x1b' not in page.detail and '\n' not in page.detail


def test_conflict_pagination_reaches_beyond_first_two_hundred(local, remote):
    from dataclasses import replace
    page = local.prepare_publication().pages[0]
    plan = local.prepare_publication()
    pages = tuple(replace(page, name=f'page-{i}.html', action='create') for i in range(205)) + tuple(
        replace(page, name=f'blocked-{i}.html', action='conflict', detail='Owned by /old') for i in range(203))
    plan = replace(plan, pages=pages)
    first = plan.preview(conflicts_only=True)
    last = plan.preview(conflicts_only=True, offset=200)
    assert first['conflict_count'] == 203 and first['page_actions'] == {'create': 205, 'conflict': 203}
    assert len(first['pages']) == 200 and first['truncated']
    assert len(last['pages']) == 3 and not last['truncated']
    assert last['pages'][-1]['name'] == 'blocked-202.html'


def test_old_server_underscore_rejection_explains_required_server_update(local, remote):
    root = Path(local.NOTE_PATH)
    (root / 'note.md').rename(root / '_note.md')
    remote.routes = {'valid': False, 'conflicts': [{'name': '_note', 'detail': 'Invalid publication route segment; use lowercase ASCII letters, digits, and hyphens.'}]}
    page = local.prepare_publication().pages[0]
    assert page.action == 'conflict' and 'update the deployed server' in page.detail
    assert 'Invalid publication route segment' in page.detail


def test_explicit_route_capability_cannot_be_overridden_by_valid_preview(local, remote):
    root = Path(local.NOTE_PATH)
    (root / 'note.md').rename(root / '_note.md')
    remote.capabilities['route_segments'] = 'ascii-hyphen-1'
    assert local.prepare_publication().pages[0].action == 'conflict'
