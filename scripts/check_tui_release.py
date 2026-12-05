"""Verify a selected Pretty Notebook TUI artifact pair and write its receipt."""

import argparse
import hashlib
import json
import tarfile
import tomllib
from configparser import ConfigParser
from email.parser import BytesParser
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def metadata(raw, project):
    package = BytesParser().parsebytes(raw)
    expected = (
        project["name"],
        project["version"],
        project["requires-python"],
        project["license"],
    )
    actual = tuple(
        package[key]
        for key in ("Name", "Version", "Requires-Python", "License-Expression")
    )
    if actual != expected:
        raise ValueError(f"Unexpected TUI metadata: {actual!r}")
    if not package.get_payload().strip():
        raise ValueError("The TUI description is missing")


def qualified_artifacts(directory: Path, tag: str) -> dict:
    project = tomllib.loads((ROOT / "apps/tui/pyproject.toml").read_text())["project"]
    version = project["version"]
    if tag != f"prettynb-tui-v{version}":
        raise ValueError("The release tag must match the TUI package version")
    stem = f"prettynb_tui-{version}"
    wheel = directory / f"{stem}-py3-none-any.whl"
    source = directory / f"{stem}.tar.gz"
    if {file for file in directory.iterdir() if file.name != ".gitignore"} != {
        wheel,
        source,
    }:
        raise ValueError("Expected exactly one Pretty Notebook TUI wheel and sdist")

    with ZipFile(wheel) as archive:
        metadata(archive.read(f"{stem}.dist-info/METADATA"), project)
        entries = ConfigParser()
        entries.read_string(archive.read(f"{stem}.dist-info/entry_points.txt").decode())
        if dict(entries["console_scripts"]) != project["scripts"]:
            raise ValueError("Unexpected TUI console entry points")
        for name in ("__init__.py", "__main__.py", "cli.py", "workbench.py"):
            archive.getinfo(f"prettynb_tui/{name}")
        if any(
            not name.startswith(("prettynb_tui/", f"{stem}.dist-info/"))
            for name in archive.namelist()
        ):
            raise ValueError("Unexpected package data in the TUI wheel")

    with tarfile.open(source, "r:gz") as archive:
        if any(
            name != stem and not name.startswith(f"{stem}/")
            for name in archive.getnames()
        ):
            raise ValueError("Source files must use the TUI archive prefix")
        for name in (
            "src/prettynb_tui/cli.py",
            "pyproject.toml",
            "README.md",
            "LICENSE",
        ):
            archive.getmember(f"{stem}/{name}")
        with archive.extractfile(f"{stem}/PKG-INFO") as stream:
            metadata(stream.read(), project)

    files = []
    for artifact in (wheel, source):
        with artifact.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        files.append(
            {
                "filename": artifact.name,
                "bytes": artifact.stat().st_size,
                "sha256": digest,
            }
        )
    return {
        "distribution": project["name"],
        "version": version,
        "tag": tag,
        "artifacts": files,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()
    print(json.dumps(qualified_artifacts(args.directory, args.tag), indent=2))


if __name__ == "__main__":
    main()
