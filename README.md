<table>
  <tr>
    <td><img src="https://raw.githubusercontent.com/wispsy/prettynb/main/docs/_static/prettynb-avatar.png" width="75" alt="" /></td>
    <td>
      <h1>prettynb</h1>
      <a href="https://pypi.org/project/prettynb/"><img src="https://img.shields.io/pypi/v/prettynb" alt="PyPI" /></a>
      <a href="https://pypi.org/project/prettynb/"><img src="https://img.shields.io/pypi/pyversions/prettynb" alt="Supported Python versions" /></a>
    </td>
  </tr>
</table>


A pretty notebook engine for interconnected Markdown notes: a Python library,
a command-line interface, and an optional Expose API web publisher.

`prettynb` is the single name for the repository, PyPI distribution, Python
package and executable. Python 3.14 or newer is required.

## Quickstart

```sh
python -m pip install prettynb==0.18.0
prettynb --help
```

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from prettynb import Notebook

with TemporaryDirectory() as directory:
    root = Path(directory)
    (root / "hello.md").write_text("# Hello\n", encoding="utf-8")
    notebook = Notebook.open(root)
    assert notebook.get("hello", fuzzy=False) is not None
```

A notebook is an existing directory of Markdown files. Wiki links, tags, stable
note identities, pending edits, checked publication, search, navigation, appearance
preferences and operation logs build on those files. Opening a notebook reads
its contents; use `prettynb init PATH` to create `.prettynb` configuration and state.

The namespace rename is a breaking boundary. Legacy imports, commands,
configuration names and transition distributions are removed. Read the
[package migration guide](docs/package-migration.md) before switching an existing
installation or preparing a new web deployment.

Install the publisher with `pip install prettynb-web` or
`pip install 'prettynb[web]'`. Both select the same web wheel. Its supported
profile uses up to four coordinated workers, one local SQLite database,
explicitly owned public notebooks and a TLS reverse proxy. Read the
[deployment contract](docs/web.md) before exposing it.
The experimental macOS URL handlers remain unsupported.

Typed properties and read-only [queries](docs/metadata.md) project current note
metadata without rewriting source. [Remote lifecycle commands](docs/remote.md)
preview checked moves, deletions and pruning before explicit application.

Large notebooks share publication graph work, reuse dependency-checked rendered
pages, and report planning progress. See [publication performance](docs/publication-performance.md)
for directory selection, discovery exclusions and measured scale results.

[Documentation](docs/index.md) · [Tutorial](docs/tutorials.md) · [API and CLI](docs/reference.md) · [0.14.0 release notes](docs/release-0.14.0.md) · [Versions](docs/versions.md) · [Roadmap](docs/roadmap.md)

```mermaid
graph BT
    Notebook[(Notebook)]
    Note[(Note)] --> Notebook
    Link --> Note
    Url --> Note
    CodeBlock --> Note
    Tag --> Note
```
