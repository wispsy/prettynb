import json
from dataclasses import replace
from pathlib import Path
from stat import S_IMODE
from uuid import uuid4

import pytest
from prettynb._internal import http
from cli_runner import CliRunner

from prettynb import Notebook
from prettynb._internal import publication_plan as plans, publication_state as state
from prettynb.cli import cli

SERVER_ID = "a02a9862-f303-41b8-baa0-ef6c1eb04e3f"


class Response:
    def __init__(self, payload, status=200, headers=None):
        self.payload, self.status_code, self.headers = payload, status, headers or {}

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise http.HTTPError(f"HTTP {self.status_code}", response=self)


class CheckedRemote:
    def __init__(self, monkeypatch):
        self.pages, self.images, self.writes = {}, {}, []
        self.fail_name = self.lose_name = None
        self.before_put = None
        self.counter = 0
        for name in ("get", "post", "put", "delete"):
            monkeypatch.setattr(http, name, getattr(self, name))

    def get(self, url, **kwargs):
        if url.endswith("/capabilities"):
            return Response({"protocol": "revision-1", "content_hashes": True, "checked_publications": True,
                             "checked_images": True, "single_notebook": True})
        assert url.endswith("/inventory")
        return Response({"notebook_id": SERVER_ID, "pages": list(self.pages.values()), "images": list(self.images.values())})

    def post(self, url, **kwargs):
        assert url.endswith("/api/routes/preview")
        return Response({"valid": True, "conflicts": []})

    def _matches(self, headers, current):
        if headers.get("If-None-Match") == "*":
            return current is None
        return current is not None and headers.get("If-Match") == current["etag"]

    def seed(self, name, data=None):
        data = data or {"name": name[:-5], "title": name, "aliases": [], "source_hash": "0" * 64,
                        "rendered_hash": "0" * 64, "renderer_fingerprint": "0" * 64}
        self.counter += 1
        old = self.pages.get(name)
        self.pages[name] = {"pub_name": name, "etag": f'"page-{self.counter}"',
            "id": old["id"] if old else str(uuid4()), "notebook_id": SERVER_ID,
            "revision": old["revision"] + 1 if old else 1,
            **{key: data[key] for key in ("title", "aliases", "source_hash", "rendered_hash", "renderer_fingerprint")}}
        return self.pages[name]

    def put(self, url, **kwargs):
        if self.before_put:
            callback, self.before_put = self.before_put, None
            callback()
        headers = kwargs["headers"]
        if url.endswith("/image"):
            name, data, _ = kwargs["files"]["file"]
            self.writes.append(("image", name, headers))
            if name == self.fail_name:
                return Response({}, 500)
            if not self._matches(headers, self.images.get(name)):
                return Response({}, 412)
            image_hash = plans.digest(data)
            record = {"name": name, "source_hash": image_hash, "etag": f'"sha256-{image_hash}"'}
            self.images[name] = record
            return Response(record, headers={"ETag": record["etag"]})
        data = kwargs["json"]
        name = data["name"] + ".html"
        self.writes.append(("page", name, headers))
        if name == self.fail_name:
            return Response({}, 500)
        if not self._matches(headers, self.pages.get(name)):
            return Response({}, 412)
        record = self.seed(name, data)
        if name == self.lose_name:
            self.lose_name = None
            raise http.ConnectionError("response lost after successful commit")
        return Response({"name": data["name"], "revision": record["revision"], "etag": record["etag"],
                         "rendered_hash": record["rendered_hash"]}, headers={"ETag": record["etag"]})

    def delete(self, url, **kwargs):
        name = url.split("/publication/", 1)[1] + ".html"
        self.writes.append(("delete", name, kwargs["headers"]))
        if not self._matches(kwargs["headers"], self.pages.get(name)):
            return Response({}, 412)
        del self.pages[name]
        return Response({"name": name[:-5], "deleted": True})


@pytest.fixture
def local(tmp_path):
    root, images = tmp_path / "notes", tmp_path / "images"
    root.mkdir()
    images.mkdir()
    (root / "note.md").write_text("#public\nFirst")
    return Notebook(root, settings={"API_BASE": "https://publish.example", "IMG_PATH": str(images)}, settings_file="off")


@pytest.fixture
def remote(monkeypatch):
    return CheckedRemote(monkeypatch)


def receipt_path(local):
    return Path(local.NOTE_PATH) / ".prettynb" / "sync.json"


def test_checked_execution_persists_private_receipts_and_retries_skip_matching_content(local, remote):
    assert local.post_commits_to_web_api(stage_only=True)["dry_run"]
    assert remote.writes == [] and not receipt_path(local).exists()
    result = local.post_commits_to_web_api()
    assert result["pages"][0]["action"] == "create"
    saved = json.loads(receipt_path(local).read_text())["targets"][local.API_BASE]
    assert saved["pages"]["note.html"]["etag"] == remote.pages["note.html"]["etag"]
    assert S_IMODE(receipt_path(local).stat().st_mode) == 0o600
    count = len(remote.writes)
    assert local.post_commits_to_web_api()["pages"][0]["action"] == "unchanged"
    assert len(remote.writes) == count


def test_execution_validation_shares_graph_for_linked_pages(local, remote, monkeypatch):
    root = Path(local.NOTE_PATH)
    (root / "note.md").write_text("#public\n[[second]]")
    (root / "second.md").write_text("#public\n[[note]]")
    plan = local.prepare_publication()
    original = local.graph_index
    calls = []
    def graph_index():
        calls.append(True)
        return original()
    monkeypatch.setattr(local, "graph_index", graph_index)
    local.execute_publication(plan)
    assert len(calls) == 1


def test_execution_reuses_clean_parsed_sources(local, remote, monkeypatch):
    plan = local.prepare_publication()
    def unexpected(*args, **kwargs):
        raise AssertionError("Execution should not reparse unchanged sources")
    monkeypatch.setattr(local, "open_md", unexpected)
    local.execute_publication(plan)
    assert remote.writes


def test_successful_execution_persists_cache_for_the_next_process(local, remote, monkeypatch):
    local.post_commits_to_web_api()
    cache_path = Path(local.NOTE_PATH) / ".prettynb/render-cache.json"
    assert cache_path.exists() and S_IMODE(cache_path.stat().st_mode) == 0o600
    reopened = Notebook(local.NOTE_PATH, settings={"API_BASE": local.API_BASE}, settings_file="off")
    def unexpected(note):
        raise AssertionError("A verified cached page should not render during preview")
    monkeypatch.setattr(reopened, "convert_to_html", unexpected)
    assert reopened.prepare_publication().pages[0].action == "unchanged"


def test_cached_html_cannot_bypass_execution_render_validation(local, remote):
    local.post_commits_to_web_api()
    cache_path = Path(local.NOTE_PATH) / ".prettynb/render-cache.json"
    data = json.loads(cache_path.read_text())
    data["entries"][0][1] = "Forged cached HTML"
    data["entries"][0][2] = plans.digest(b"Forged cached HTML")
    cache_path.write_text(json.dumps(data))
    reopened = Notebook(local.NOTE_PATH, settings={"API_BASE": local.API_BASE}, settings_file="off")
    plan = reopened.prepare_publication()
    assert plan.pages[0].content == "Forged cached HTML"
    before = list(remote.writes)
    with pytest.raises(ValueError, match="rendered pages"):
        reopened.execute_publication(plan)
    assert remote.writes == before


@pytest.mark.parametrize("change", ["source", "target", "settings", "image", "content"])
def test_snapshot_binding_changes_stop_before_remote_mutation(local, remote, change):
    if change == "image":
        (Path(local.NOTE_PATH) / "note.md").write_text("#public\n![[photo.png]]")
        (Path(local.IMG_PATH) / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\nFirst")
    plan = local.prepare_publication()
    if change == "source":
        (Path(local.NOTE_PATH) / "note.md").write_text("#public\nChanged")
    elif change == "target":
        local.API_BASE = "https://other.example"
    elif change == "settings":
        local.config["HIDE_COMMIT_TAG"] = True
    elif change == "image":
        (Path(local.IMG_PATH) / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\nChanged")
    else:
        plan = replace(plan, pages=(replace(plan.pages[0], content="Forged"),))
    with pytest.raises(ValueError, match="no longer matches"):
        local.execute_publication(plan)
    assert remote.writes == [] and not receipt_path(local).exists()


def test_stale_remote_after_planning_and_during_put_cannot_overwrite(local, remote):
    local.post_commits_to_web_api()
    (Path(local.NOTE_PATH) / "note.md").write_text("#public\nLocal second")
    plan = local.prepare_publication()
    remote.seed("note.html")
    before = len(remote.writes)
    with pytest.raises(ValueError, match="Remote representation changed"):
        local.execute_publication(plan)
    assert len(remote.writes) == before
    reviewed = local.prepare_publication(accept_remote=True)
    remote.before_put = lambda: remote.seed("note.html")
    with pytest.raises(http.HTTPError, match="412"):
        local.execute_publication(reviewed)


def test_remote_divergence_becomes_a_plan_conflict_until_explicitly_accepted(local, remote):
    local.post_commits_to_web_api()
    remote.seed("note.html")
    plan = local.prepare_publication()
    assert plan.pages[0].action == "conflict"
    before = len(remote.writes)
    with pytest.raises(ValueError, match="conflicts"):
        local.execute_publication(plan)
    assert len(remote.writes) == before
    assert local.prepare_publication(accept_remote=True).pages[0].action == "update"
    local.post_commits_to_web_api(accept_remote=True)
    assert local.prepare_publication().pages[0].action == "unchanged"


def test_partial_success_is_checkpointed_and_failure_stops_before_prune(local, remote):
    (Path(local.NOTE_PATH) / "second.md").write_text("#public\nSecond")
    remote.seed("stale.html")
    remote.fail_name = "second.html"
    with pytest.raises(http.HTTPError, match="500"):
        local.post_commits_to_web_api(prune=True)
    saved = json.loads(receipt_path(local).read_text())["targets"][local.API_BASE]
    assert set(saved["pages"]) == {"note.html"}
    assert "stale.html" in remote.pages
    assert not any(kind == "delete" for kind, _, _ in remote.writes)
    remote.fail_name = None
    plan = local.prepare_publication(prune=True)
    assert plan.pages[0].action == "unchanged"
    local.execute_publication(plan)
    assert "stale.html" not in remote.pages
    assert sum(kind == "page" and name == "note.html" for kind, name, _ in remote.writes) == 1


def test_lost_success_response_is_recovered_by_authoritative_matching_inventory(local, remote):
    remote.lose_name = "note.html"
    with pytest.raises(http.ConnectionError):
        local.post_commits_to_web_api()
    assert not receipt_path(local).exists()
    plan = local.prepare_publication()
    assert plan.pages[0].action == "unchanged"
    local.execute_publication(plan)
    assert remote.pages["note.html"]["revision"] == 1 and receipt_path(local).exists()


def test_failed_atomic_receipt_write_keeps_previous_checkpoint_and_is_recoverable(local, remote, monkeypatch):
    local.post_commits_to_web_api()
    before = receipt_path(local).read_bytes()
    (Path(local.NOTE_PATH) / "note.md").write_text("#public\nSecond")
    def fail_replace(*args):
        raise OSError("receipt disk full")
    with monkeypatch.context() as patch:
        patch.setattr(state.os, "replace", fail_replace)
        with pytest.raises(OSError, match="disk full"):
            local.post_commits_to_web_api(prune=True)
    assert receipt_path(local).read_bytes() == before
    assert not list(receipt_path(local).parent.glob(".sync-*.tmp"))
    assert not (receipt_path(local).parent / "sync.lock").exists()
    assert local.prepare_publication().pages[0].action == "unchanged"
    local.post_commits_to_web_api()
    assert receipt_path(local).read_bytes() != before


def test_source_edit_during_uploads_stops_before_prune(local, remote):
    remote.seed("stale.html")
    remote.before_put = lambda: (Path(local.NOTE_PATH) / "note.md").write_text("#public\nExternal edit")
    with pytest.raises(ValueError, match="snapshot"):
        local.post_commits_to_web_api(prune=True)
    assert "stale.html" in remote.pages
    assert not any(kind == "delete" for kind, _, _ in remote.writes)


def test_image_failure_stops_before_page_uploads_and_prune(local, remote):
    (Path(local.NOTE_PATH) / "note.md").write_text("#public\n![[photo.png]]")
    (Path(local.IMG_PATH) / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\nFirst")
    remote.seed("stale.html")
    remote.fail_name = "photo.png"
    with pytest.raises(http.HTTPError):
        local.post_commits_to_web_api(prune=True)
    assert all(kind == "image" for kind, _, _ in remote.writes)
    assert not receipt_path(local).exists()


def test_changed_corrupt_or_symlinked_receipts_fail_before_remote_writes(local, remote, tmp_path):
    plan = local.prepare_publication()
    receipt_path(local).parent.mkdir()
    receipt_path(local).write_text('{"version":1,"targets":{}}')
    with pytest.raises(ValueError, match="Sync receipts changed"):
        local.execute_publication(plan)
    receipt_path(local).write_text("not json")
    with pytest.raises(ValueError, match="Unreadable"):
        local.prepare_publication()
    receipt_path(local).unlink()
    outside = tmp_path / "outside.json"
    outside.write_text('{"version":1,"targets":{}}')
    receipt_path(local).symlink_to(outside)
    with pytest.raises(ValueError, match="symlinks"):
        local.prepare_publication()
    assert remote.writes == []


def test_checked_cli_preview_and_execution_report_conflicts_with_nonzero_exit(local, remote, monkeypatch):
    monkeypatch.setenv("NOTE_PATH", local.NOTE_PATH)
    monkeypatch.setenv("API_BASE", local.API_BASE)
    monkeypatch.setenv("PRETTYNB_SETTINGS", "off")
    preview = CliRunner().invoke(cli, ["publish", "plan", "--json", "--mode", "checked", "--prune"])
    assert preview.exit_code == 0 and json.loads(preview.stdout)["mode"] == "revision-1"
    assert "Rendering publications... 1 / 1" in preview.stderr
    assert "Publication plan ready" in preview.stderr
    assert not receipt_path(local).exists()
    assert CliRunner().invoke(cli, ["publish", "apply", "--mode", "checked"]).exit_code == 0
    remote.seed("note.html")
    failed = CliRunner().invoke(cli, ["publish", "apply", "--mode", "checked"])
    assert failed.exit_code == 1 and "conflicts" in failed.output


def test_forged_prune_action_cannot_delete_a_current_local_publication(local, remote):
    local.post_commits_to_web_api()
    plan = local.prepare_publication(prune=True)
    forged = replace(plan, pages=(replace(plan.pages[0], action="delete"),))
    before = len(remote.writes)
    with pytest.raises(ValueError, match="invalid actions"):
        local.execute_publication(forged)
    assert len(remote.writes) == before and "note.html" in remote.pages


def test_invalid_success_receipt_stops_before_prune_and_inventory_recovers(local, remote, monkeypatch):
    remote.seed("stale.html")
    original = http.put
    def invalid_receipt(*args, **kwargs):
        response = original(*args, **kwargs)
        response.headers["ETag"] = '"unexpected"'
        return response
    with monkeypatch.context() as patch:
        patch.setattr(http, "put", invalid_receipt)
        with pytest.raises(ValueError, match="Invalid checked publication receipt"):
            local.post_commits_to_web_api(prune=True)
    assert "stale.html" in remote.pages and not receipt_path(local).exists()
    assert local.prepare_publication().pages[0].action == "unchanged"


def test_directory_plan_keeps_full_link_context_and_only_selected_images(local, remote):
    root = Path(local.NOTE_PATH)
    (root / "section").mkdir()
    (root / "section/one.md").write_text("#public\n[[note]]")
    (root / "note.md").write_text("#public\n![[missing.png]]")
    local.config.update(NOTE_NESTED="all", ROUTE_MODE="hierarchical")
    remote.seed("note.html")
    plan = local.prepare_publication(directory="section")
    assert plan.directory == "section" and plan.images == ()
    assert [(page.name, page.action) for page in plan.pages] == [("section/one.html", "create"), ("note.html", "preserve")]
    assert "href='/note'" in plan.pages[0].content
    local.execute_publication(plan)
    assert [(kind, name) for kind, name, _ in remote.writes] == [("page", "section/one.html")]


@pytest.mark.parametrize("custom_route", [False, True])
def test_directory_prune_uses_acknowledged_source_ownership(local, remote, custom_route):
    root = Path(local.NOTE_PATH)
    (root / "section").mkdir()
    (root / "section/one.md").write_text("#public\nSelected")
    local.config.update(NOTE_NESTED="all", ROUTE_MODE="hierarchical")
    if custom_route:
        local.config["PUBLICATION_ROUTES"] = {"section/one.md": "/custom"}
    local.post_commits_to_web_api()
    selected = "custom.html" if custom_route else "section/one.html"
    remote.seed("section/unknown.html")
    (root / "section/one.md").unlink()
    plan = local.prepare_publication(directory="section", prune=True)
    actions = {page.name: page.action for page in plan.pages}
    assert actions == {selected: "delete", "note.html": "preserve", "section/unknown.html": "preserve"}
    local.execute_publication(plan)
    assert set(remote.pages) == {"note.html", "section/unknown.html"}


def test_directory_prune_preserves_routes_now_claimed_by_unselected_sources(local, remote):
    root = Path(local.NOTE_PATH)
    (root / "section").mkdir()
    (root / "section/one.md").write_text("#public\nSelected")
    local.config.update(NOTE_NESTED="all", PUBLICATION_ROUTES={"section/one.md": "/shared"})
    local.post_commits_to_web_api()
    (root / "section/one.md").unlink()
    local.config["PUBLICATION_ROUTES"] = {"note.md": "/shared"}
    plan = local.prepare_publication(directory="section", prune=True)
    assert all(page.action == "preserve" for page in plan.pages)
    forged = replace(plan, pages=tuple(replace(page, action="delete") if page.name == "shared.html" else page for page in plan.pages))
    before = list(remote.writes)
    with pytest.raises(ValueError, match="outside its acknowledged"):
        local.execute_publication(forged)
    assert remote.writes == before


def test_excluded_sources_are_preserved_and_unscoped_pruning_is_refused(local, remote):
    root = Path(local.NOTE_PATH)
    (root / "section").mkdir()
    for name in ("keep", "excluded"):
        (root / f"section/{name}.md").write_text("#public\nBody")
    local.config.update(NOTE_NESTED="all", ROUTE_MODE="hierarchical")
    local.post_commits_to_web_api()
    local.config["NOTE_EXCLUDE"] = ["section/excluded.md"]
    (root / "section/keep.md").unlink()
    before = list(remote.writes)
    with pytest.raises(ValueError, match="discovery exclusions"):
        local.prepare_publication(prune=True)
    assert remote.writes == before
    plan = local.prepare_publication(directory="section", prune=True)
    assert {page.name: page.action for page in plan.pages} == {
        "section/keep.html": "delete", "section/excluded.html": "preserve", "note.html": "preserve"}
    local.execute_publication(plan)
    assert set(remote.pages) == {"section/excluded.html", "note.html"}


def test_old_receipts_without_source_paths_do_not_authorize_scoped_deletion(local, remote):
    root = Path(local.NOTE_PATH)
    (root / "section").mkdir()
    (root / "section/one.md").write_text("#public\nBody")
    local.config.update(NOTE_NESTED="all", ROUTE_MODE="hierarchical")
    local.post_commits_to_web_api()
    path = receipt_path(local)
    data = json.loads(path.read_text())
    for page in data["targets"][local.API_BASE]["pages"].values():
        page.pop("source_path")
    path.write_text(json.dumps(data))
    (root / "section/one.md").unlink()
    plan = local.prepare_publication(directory="section", prune=True)
    assert all(page.action == "preserve" for page in plan.pages)


def test_forged_directory_prune_cannot_delete_unrelated_pages(local, remote):
    root = Path(local.NOTE_PATH)
    (root / "section").mkdir()
    local.post_commits_to_web_api()
    plan = local.prepare_publication(directory="section", prune=True)
    forged = replace(plan, pages=tuple(replace(page, action="delete") for page in plan.pages))
    before = list(remote.writes)
    with pytest.raises(ValueError, match="outside its acknowledged"):
        local.execute_publication(forged)
    assert remote.writes == before


def test_discovery_changes_after_planning_stop_execution(local, remote):
    plan = local.prepare_publication()
    local.config["NOTE_EXCLUDE"] = ["absent"]
    with pytest.raises(ValueError, match="discovery settings"):
        local.execute_publication(plan)
    assert remote.writes == []


@pytest.mark.parametrize("directory", ["../outside", "/absolute", ".", "a//b", "missing", "a\\b", ""])
def test_invalid_publication_directories_fail_early(local, remote, directory):
    with pytest.raises(ValueError):
        local.prepare_publication(directory=directory)
    assert remote.writes == []


def test_symlinked_outside_directory_and_legacy_selection_are_refused(local, remote, tmp_path):
    root = Path(local.NOTE_PATH)
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "escape").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="inside the notebook"):
        local.prepare_publication(directory="escape")
    (root / "section").mkdir()
    with pytest.raises(ValueError, match="requires checked"):
        local.prepare_publication(directory="section", mode="legacy")


def test_cli_directory_preview_reports_selected_scope(local, remote, monkeypatch):
    root = Path(local.NOTE_PATH)
    (root / "section").mkdir()
    (root / "section/one.md").write_text("#public\nBody")
    monkeypatch.setenv("NOTE_PATH", str(root))
    monkeypatch.setenv("API_BASE", local.API_BASE)
    monkeypatch.setenv("NOTE_NESTED", "all")
    monkeypatch.setenv("PRETTYNB_SETTINGS", "off")
    result = CliRunner().invoke(cli, ["publish", "plan", "--json", "--directory", "section", "--mode", "checked"])
    assert result.exit_code == 0, result.output
    preview = json.loads(result.stdout)
    assert preview["directory"] == "section"
    assert [page["source_path"] for page in preview["pages"]] == ["section/one.md"]
