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


A pretty notebook engine for interconnected Markdown notes, with a Python
library, command-line interface and optional Expose API web publisher.

The distribution, Python package and executable share one name: `prettynb`.
Python 3.14 or newer is required.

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

A notebook is an existing directory of Markdown files. Notes have explicit
wiki-link, tag, code-block and URL models; Markdown remains the authoritative
content. The library provides stable note identities, checked saves and renames,
publication plans, search, navigation, local rendering and durable operation logs.

Opening reads files without prompting or creating configuration. Initialize
explicitly with `prettynb init PATH`; configuration and private state live under
`.prettynb/`. `NOTE_PATH` selects the notebook for environment-based use.

This is a breaking rename with no legacy import, executable or configuration
aliases. See the [namespace guide](https://github.com/wispsy/prettynb/blob/main/docs/package-migration.md)
before switching existing installations.

- [Workflow tutorial](https://github.com/wispsy/prettynb/blob/main/docs/tutorials.md)
- [Settings and profiles](https://github.com/wispsy/prettynb/blob/main/docs/settings.md)
- [API and CLI reference](https://github.com/wispsy/prettynb/blob/main/docs/reference.md)
- [Checked publishing](https://github.com/wispsy/prettynb/blob/main/docs/checked-publishing.md)
- [Web deployment](https://github.com/wispsy/prettynb/blob/main/docs/web.md)
- [Source and issue queue](https://github.com/wispsy/prettynb)

Install the separate web publisher with `pip install prettynb-web` or
`pip install 'prettynb[web]'`.
Its supported profile is one Serve Runner pool with 1–4 coordinated Serve ASGI workers,
one local SQLite database, trusted editors and a TLS reverse proxy. Hosted
activation and the experimental macOS URL handlers remain separate from the
core package contract.
