"""Verify the single prettynb distribution and its installed entry point."""

from configparser import ConfigParser
from email.parser import BytesParser
from pathlib import Path
import tomllib
from zipfile import ZipFile


def check_distributions(directory=Path("dist/prettynb")):
    project = tomllib.loads(Path("pyproject.toml").read_text())["project"]
    wheel_path, = directory.glob("*.whl")
    with ZipFile(wheel_path) as wheel:
        files = wheel.namelist()
        metadata_path, = [path for path in files if path.endswith(".dist-info/METADATA")]
        metadata = BytesParser().parsebytes(wheel.read(metadata_path))
        assert metadata["Name"] == "prettynb"
        assert metadata["Version"] == project["version"]
        assert metadata["Requires-Python"] == ">=3.14"
        assert metadata["License-Expression"] == "MIT"
        requirements = metadata.get_all("Requires-Dist", [])
        assert not any(item.lower().startswith("markdown") and ";" not in item for item in requirements), "Python-Markdown must remain optional"
        assert not any(path.startswith(("pnbp/", "pretty_notebook/")) for path in files)
        assert "prettynb/markdown/parser.py" in files
        assert "prettynb/markdown/dialect.py" in files
        assert "prettynb/__init__.py" in files
        assert any(path.startswith("prettynb/resources/deploy/") for path in files)
        entry_path, = [path for path in files if path.endswith(".dist-info/entry_points.txt")]
        entries = ConfigParser()
        entries.read_string(wheel.read(entry_path).decode())
        assert dict(entries["console_scripts"]) == {"prettynb": "prettynb.cli:cli"}
    print(f"Verified prettynb {project['version']} with one namespace and executable.")


if __name__ == "__main__":
    check_distributions()
