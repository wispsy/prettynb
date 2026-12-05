import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from prettynb import Notebook


class NotebookCommandsTest(unittest.TestCase):
    def test_search_preview_move_plan_are_read_only(self):
        def invoke(*arguments):
            result = subprocess.run(
                [sys.executable, "-I", "-m", "prettynb_tui", *arguments],
                capture_output=True,
                check=True,
                timeout=15,
            )
            return json.loads(result.stdout)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            note = root / "sample.md"
            note.write_text("# Sample\n\nA café notebook.\n", encoding="utf-8")
            Notebook.open(root).initialize_identities()
            before = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*")
                if path.is_file()
            }
            matches = invoke("search", str(root), "café")
            name = matches[0]["name"]
            self.assertIn("café", invoke("preview", str(root), name)["markdown"])
            plan = invoke("move-plan", str(root), "sample.md", "archive/sample.md")
            self.assertTrue(plan["dry_run"])
            after = {
                path.relative_to(root): path.read_bytes()
                for path in root.rglob("*")
                if path.is_file()
            }
            self.assertEqual(after, before)
