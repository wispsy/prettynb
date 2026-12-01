# The prettynb namespace

The 0.13.0 baseline uses **prettynb** for the repository, distribution, Python
package and executable. It replaces `pretty-notebook`, `pretty_notebook` and
`pnbp` without compatibility aliases or a transition distribution.

```sh
python -m pip uninstall pretty-notebook pnbp
python -m pip install prettynb==0.13.0
prettynb --help
```

```python
from prettynb import Notebook, Note
```

Only `prettynb` is published. Old registry projects are managed separately by
the owner. Use a fresh virtual environment when possible; installing the new
package does not uninstall independently installed old distributions.

## Notebook configuration

Back up existing Markdown and private state before changing an installation.
Update imports and scripts, then initialize the notebook deliberately with
`prettynb init PATH`. Opening existing Markdown alone does not create state.

The configuration contract uses `.prettynb/settings.json`, private
`.prettynb/secrets.json`, and `PRETTYNB_SETTINGS`, `PRETTYNB_PROFILE` and
`PRETTYNB_PROFILES`. The profile registry defaults to
`~/.config/prettynb/profiles.json`. Existing portable setting keys such as
`NOTE_NESTED` and `TITLE` retain their meaning.

Old `.pnbp` state, `pnbp_settings.json`, `PNBP_*` switches and old profile
registries are not discovered or migrated. The former `init --migrate` option
is removed. Review and copy required portable settings into the new settings
file explicitly; keep `API_TOKEN` only in the private secret file, environment
or an explicit API argument. Retain old state backups for any manually planned
identity, publication or recovery reconciliation.

Retired private state stays excluded from note discovery and notebook Git
commits, including `NOTE_NESTED=all`. This protects old drafts and credentials
without loading them. Review any unrelated Git tooling separately before
sharing a notebook that still contains old private files.

## Web and deployment

Use `PRETTYNB_*` environment variables, `X-PRETTYNB-*` application headers,
`prettynb` service/container names and the generated deployment paths. Browser
preferences and web database tables also use the new namespace. Previously
issued configuration and backup bundles are tied to their original application
identity and must not be treated as prettynb bundles.

Prepare a fresh web state directory and database, configure secrets explicitly,
then bootstrap ownership and republish reviewed Markdown. There is no automated
legacy database conversion. Do not perform an in-place namespace upgrade against
a running legacy site. The [deployment guide](vps-deployment.md) describes the
new profile; this release does not itself change any live deployment.

## Publishing and development

The repository is [wispsy/prettynb](https://github.com/wispsy/prettynb).
`release.yaml` builds and publishes one wheel and source distribution through
the existing `pypi` environment and PyPI trusted publishing. There is no
compatibility publishing job.

`uv.lock` records the development resolution, and the web application keeps its
separate hashed dependency locks. This rename does not change dependency
versions. Historical release notes retain the identities of the artifacts
actually published at the time.
