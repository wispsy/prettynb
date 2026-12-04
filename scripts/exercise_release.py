"""Exercise an installed release with fresh synthetic notebook data."""

import argparse
from importlib.metadata import distribution, version
from importlib.util import find_spec
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from prettynb import Notebook
from prettynb.settings import initialize_notebook


def exercise(root, expected_version):
    assert version("prettynb") == expected_version
    assert all(find_spec(name) is None for name in ("pnbp", "pretty_notebook"))
    assert [(entry.name, entry.value) for entry in distribution("prettynb").entry_points] == [("prettynb", "prettynb.cli:cli")]
    if not (root / "first.md").exists():
        (root / "first.md").write_text("# Overview\n\nA café idea. #public #work\n", encoding="utf-8")
        (root / "index.md").write_text("# Index\n\n[[first#overview]] #public #work\n", encoding="utf-8")
    before = {path.name: path.read_bytes() for path in root.iterdir() if path.is_file()}
    initialize_notebook(root, dry_run=True)
    assert before == {path.name: path.read_bytes() for path in root.iterdir() if path.is_file()}
    initialize_notebook(root)
    assert (root / ".prettynb/settings.json").is_file()
    nb = Notebook.open(root, settings={"NOTE_NESTED": "all", "HTML_PATH": "html", "ROUTE_MODE": "flat"})
    nb.initialize_identities()
    note = nb.get("first", fuzzy=False)
    original_id = note.note_id
    source = (root / "first.md").read_bytes()
    note.md_out = note.current_md + "\nA pending release check.\n"
    assert nb.search("pending release check") and (root / "first.md").read_bytes() == source
    note = note.save(nb)
    assert note.note_id == original_id and not note.is_unsaved
    nb.rename_note("first", "overview")
    assert nb.get("overview", fuzzy=False).note_id == original_id
    assert "[[overview#overview]]" in nb.get("index", fuzzy=False).current_md
    nb.generate_note("guides/deep", "# Deep note\n\n#public #work\n")
    assert "/guides-deep" in {route["route"] for route in nb.publication_routes()["routes"]}
    nb.generate_note("guides/__builtins__", "# Literal route\n\n#public\n\n## Metadata\n\n```yaml\nstatus: active\npriority: 2\ntags: [release]\n```\n")
    selected = nb.query.notes(tag=" #release ", properties={"priority": 2})
    assert len(selected) == 1 and selected[0].properties["status"] == "active"
    assert type(selected[0].properties["priority"]) is int
    selected[0].md_out = selected[0].md.replace("status: active", "status: pending")
    assert nb.query.notes(properties={"status": "pending"}) == selected
    selected[0].discard_changes()
    assert selected[0].properties["status"] == "active"
    assert hasattr(nb.remote, "plan_move") and hasattr(nb.remote, "plan_prune")
    subprocess.run([sys.executable, "-m", "prettynb.cli", "remote", "move", "--help"], check=True, capture_output=True)
    nb.write_commits_to_local_html()
    hierarchical = Notebook.open(root, settings={"NOTE_NESTED": "all", "HTML_PATH": "html", "ROUTE_MODE": "hierarchical"})
    assert "/guides/deep" in {route["route"] for route in hierarchical.publication_routes()["routes"]}
    assert hierarchical.get("overview", fuzzy=False).note_id == original_id
    assert hierarchical.navigation_index(public_only=True).directory().directories == ("guides",)
    assert hierarchical.search("café", tags=("work",))
    hierarchical.write_commits_to_local_html()
    assert (root / "html/guides/deep.html").is_file()
    assert (root / "html/guides/__builtins__.html").is_file()
    assert "/guides/__builtins__" in {route["route"] for route in hierarchical.publication_routes()["routes"]}
    # An installed client explains an older server without any network access.
    class Response:
        def __init__(self, data):
            self.data = data
        def json(self):
            return self.data
    def old_server(method, path, **kwargs):
        if path.endswith("capabilities"):
            return Response({"protocol": "revision-1", "content_hashes": True,
                "checked_publications": True, "checked_images": True, "single_notebook": True})
        if path.endswith("inventory"):
            return Response({"notebook_id": "00000000-0000-0000-0000-000000000001", "pages": [], "images": []})
        assert path == "/api/routes/preview"
        conflicts = [{"name": claim["name"], "detail": "Invalid publication route segment; use lowercase ASCII letters, digits, and hyphens."}
            for claim in kwargs["json"] if "_" in claim["name"]]
        return Response({"valid": not conflicts, "conflicts": conflicts})
    hierarchical.API_BASE = "https://publish.example"
    hierarchical._api_request = old_server
    plan = hierarchical.prepare_publication()
    conflict, = [page for page in plan.pages if page.action == "conflict"]
    assert "update the deployed server" in conflict.detail
    assert not (root / ".prettynb/sync.json").exists()
    print(json.dumps({"version": expected_version, "settings_initialization": "passed", "pending_save": "passed",
                      "identity_rename_backlinks": "passed", "flat_to_hierarchical": "passed",
                      "search_navigation": "passed", "local_publication": "passed",
                      "metadata_queries": "passed", "underscore_routes": "passed", "remote_cli": "passed",
                      "old_server_diagnostic": "passed"}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("--notebook", type=Path)
    args = parser.parse_args()
    if args.notebook is not None:
        exercise(args.notebook.resolve(), args.version)
    else:
        with TemporaryDirectory(prefix="notebook-release-") as directory:
            exercise(Path(directory), args.version)
