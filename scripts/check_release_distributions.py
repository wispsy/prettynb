"""Verify the core distribution and its optional web dependency."""

from configparser import ConfigParser
from email.parser import BytesParser
from pathlib import Path
import re
import tarfile
import tomllib
from zipfile import ZipFile


def check_distributions(directory=Path("dist/prettynb")):
    project = tomllib.loads(Path("pyproject.toml").read_text())["project"]
    assert project["name"] == "prettynb"
    wheel_path, = directory.glob("*.whl")
    source_path, = directory.glob("*.tar.gz")
    with ZipFile(wheel_path) as wheel:
        files = wheel.namelist()
        metadata_path, = [path for path in files if path.endswith(".dist-info/METADATA")]
        metadata = BytesParser().parsebytes(wheel.read(metadata_path))
        assert metadata["Name"] == "prettynb"
        assert metadata["Version"] == project["version"]
        assert metadata["Requires-Python"] == ">=3.14"
        assert metadata["License-Expression"] == "MIT"
        requirements = metadata.get_all("Requires-Dist", [])
        web_marker = re.compile(r"""\bextra\s*==\s*(['"])web\1""")
        assert any(item.startswith("prettynb-web") and web_marker.search(item) for item in requirements)
        assert "web" in metadata.get_all("Provides-Extra", [])
        names = {re.split(r"[\s\[;<>=!~]", item, maxsplit=1)[0].lower().replace("_", "-") for item in requirements}
        assert not names & {"pretty-notebook", "pnbp"}, "Legacy distributions must not be dependencies"
        assert not any(item.lower().startswith("markdown") and ";" not in item for item in requirements), "Python-Markdown must remain optional"
        assert not any(path.startswith(("pnbp/", "pretty_notebook/")) for path in files)
        assert not any(path.startswith("prettynb_web/") for path in files)
        for module in ("metadata.py", "query.py", "remote.py", "publication_session.py", "commands/remote.py"):
            assert "prettynb/" + module in files
        assert not any(set(Path(path).parts) & {".prettynb", ".pnbp"} or Path(path).name == "pnbp_settings.json" for path in files), "Private notebook state must not enter a wheel"
        assert "prettynb/markdown/parser.py" in files
        assert "prettynb/markdown/dialect.py" in files
        assert "prettynb/__init__.py" in files
        assert any(path.startswith("prettynb/resources/deploy/") for path in files)
        entry_path, = [path for path in files if path.endswith(".dist-info/entry_points.txt")]
        entries = ConfigParser()
        entries.read_string(wheel.read(entry_path).decode())
        assert dict(entries["console_scripts"]) == {"prettynb": "prettynb.cli:cli"}
        dist_info = metadata_path.split("/")[0] + "/"
        assert all(path.startswith(("prettynb/", dist_info)) for path in files)
    with tarfile.open(source_path, "r:gz") as source:
        files = source.getnames()
        prefix = f"prettynb-{project['version']}/"
        assert all(path == prefix.rstrip("/") or path.startswith(prefix) for path in files)
        assert prefix + "src/prettynb/__init__.py" in files
        assert not any(set(Path(path).parts) & {".prettynb", ".pnbp"} or Path(path).name == "pnbp_settings.json" for path in files), "Private notebook state must not enter a source distribution"
        assert not any(path.startswith((prefix + "src/pnbp/", prefix + "src/pretty_notebook/", prefix + "packages/pnbp-transition/")) for path in files)
        metadata = BytesParser().parsebytes(source.extractfile(prefix + "PKG-INFO").read())
        assert metadata["Name"] == "prettynb" and metadata["Version"] == project["version"]
    print(f"Verified prettynb {project['version']} with one namespace and executable.")


if __name__ == "__main__":
    check_distributions()
