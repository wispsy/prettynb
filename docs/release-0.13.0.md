# prettynb 0.13.0

This release initializes the singular **prettynb** namespace for the pretty
notebook engine. The existing repository, distribution, import package and CLI
now share the same name. Python 3.14 or newer is required.

```sh
python -m pip install prettynb==0.13.0
prettynb --help
```

```python
from prettynb import Notebook, Note
```

## Breaking namespace boundary

- `prettynb` replaces the old distribution, import and executable names. No
  compatibility package, forwarding modules or legacy executable is included.
- Notebook state is `.prettynb/`; profiles use `~/.config/prettynb/`. Namespace
  switches use `PRETTYNB_*`, web headers use `X-PRETTYNB-*`, and deployment
  services, container identifiers, browser preferences and database tables use
  `prettynb`.
- Old settings and profiles are not automatically discovered. The former
  `init --migrate` option is removed. Legacy namespaced web databases are
  refused before application tables are created; use fresh web state.
- Retired private state remains excluded from note discovery and notebook Git
  commits, protecting old recovery drafts and credentials.
- The supplied replacement logo appears in README, the package description
  and the generated documentation header.

Read the [namespace guide](package-migration.md) before switching an existing
installation. Preserve old Markdown and state backups, update configuration
explicitly, and review any republishing or recovery reconciliation separately.
Historical release notes continue to describe the names of the artifacts that
were actually published.

## Baseline scope

The baseline retains the existing notebook library, typed Markdown adapters,
CLI, checked publication, stable identities, search/navigation, appearance,
permissions, operation logging and deployment/recovery tools. The web publisher
uses Expose API with the established one-instance, 1–4-worker, local-SQLite
profile. Runtime dependency versions and the optional Python-Markdown backend
are unchanged. Web code remains a separate checkout application.

## Verification and publication

The release workflow builds one wheel and source distribution, verifies their
metadata, package contents and sole CLI entry point, and exercises notebook
initialization, pending edits/save, identities/renames/backlinks, route modes,
search/navigation and local publication from the installed wheel. Core, web,
browser, documentation, Linux deployment and container checks run in CI.

Only `prettynb` is uploaded through PyPI trusted publishing using `release.yaml`
and the `pypi` environment. Old PyPI projects are managed separately by the owner.
This release does not perform a live site deployment or hosted documentation
activation. Deferred product work remains in the [Project](https://github.com/orgs/wispsy/projects/20).

[GitHub release](https://github.com/wispsy/prettynb/releases/tag/v0.13.0) ·
[PyPI](https://pypi.org/project/prettynb/0.13.0/) ·
[Versioned documentation](https://github.com/wispsy/prettynb/tree/v0.13.0/docs)
