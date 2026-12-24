"""Verify that the web distribution ships its app and reviewed resources."""

from configparser import ConfigParser
from email.parser import BytesParser
from pathlib import Path
import sys
import tomllib
from zipfile import ZipFile


def check_web_distribution(directory):
    root = Path("apps/web")
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    wheel, = Path(directory).glob("prettynb_web-*.whl")
    with ZipFile(wheel) as archive:
        files = set(archive.namelist())
        metadata, = [path for path in files if path.endswith(".dist-info/METADATA")]
        metadata = BytesParser().parsebytes(archive.read(metadata))
        assert (metadata["Name"], metadata["Version"]) == (project["name"], project["version"])
        assert any(item.startswith("prettynb<") for item in metadata.get_all("Requires-Dist", []))
        entries_path, = [path for path in files if path.endswith(".dist-info/entry_points.txt")]
        entries = ConfigParser()
        entries.read_string(archive.read(entries_path).decode())
        assert dict(entries["console_scripts"]) == {"prettynb-web": "prettynb_web.launch:main"}
        expected = [root / name for name in ("main.py", "web_templates.py", "views/page_templates.py",
                                             "api/public_index.py", "api/publishing_sessions.py",
                                             "openapi.json", "web-settings.json")]
        expected.extend(path for path in (root / "static").rglob("*")
                        if path.is_file() and "imgs" not in path.relative_to(root).parts and not path.name.startswith("."))
        missing = {"prettynb_web/" + path.relative_to(root).as_posix() for path in expected} - files
        assert not missing, sorted(missing)
        assert all(not path.startswith(("prettynb/", "prettynb_web/data/", "prettynb_web/tests/")) for path in files)


if __name__ == "__main__":
    check_web_distribution(sys.argv[1] if len(sys.argv) > 1 else "dist/prettynb-web")
