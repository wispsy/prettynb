# prettynb

<p align="center">
  <img src="https://raw.githubusercontent.com/wispsy/prettynb/v0.16.0/docs/_static/prettynb.jpg" alt="prettynb" width="320">
</p>

A pretty notebook engine for interconnected Markdown notes, with a Python
library, command-line interface and optional Expose API web publisher.

The distribution, Python package and executable share one name: `prettynb`.
Python 3.14 or newer is required.

```sh
python -m pip install prettynb==0.16.0
prettynb --help
```

```python
from prettynb import Notebook, Note

nb = Notebook.open("~/notes", settings={"NOTE_NESTED": "recurs"})
note = nb.get("guides/overview", fuzzy=False)
```

A notebook is an existing directory of Markdown files. Notes have explicit
wiki-link, tag, code-block and URL models; Markdown remains the authoritative
content. The library provides stable note identities, checked saves and renames,
publication plans, search, navigation, local rendering and durable operation logs.

Opening reads files without prompting or creating configuration. Initialize
explicitly with `prettynb init PATH`; configuration and private state live under
`.prettynb/`. `NOTE_PATH` selects the notebook for environment-based use.

This is a breaking rename with no legacy import, executable or configuration
aliases. See the [namespace guide](https://github.com/wispsy/prettynb/blob/v0.16.0/docs/package-migration.md)
before switching existing installations.

- [Workflow tutorial](https://github.com/wispsy/prettynb/blob/v0.16.0/docs/tutorials.md)
- [Settings and profiles](https://github.com/wispsy/prettynb/blob/v0.16.0/docs/settings.md)
- [API and CLI reference](https://github.com/wispsy/prettynb/blob/v0.16.0/docs/reference.md)
- [Checked publishing](https://github.com/wispsy/prettynb/blob/v0.16.0/docs/checked-publishing.md)
- [Web deployment](https://github.com/wispsy/prettynb/blob/v0.16.0/docs/web.md)
- [Source and issue queue](https://github.com/wispsy/prettynb)

Install the separate web publisher with `pip install prettynb-web` or
`pip install 'prettynb[web]'`.
Its supported profile is one Serve Runner pool with 1–4 coordinated Serve ASGI workers,
one local SQLite database, trusted editors and a TLS reverse proxy. Hosted
activation and the experimental macOS URL handlers remain separate from the
core package contract.
