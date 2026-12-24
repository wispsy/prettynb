# prettynb

Pretty Notebook provides a Python library and a command-line interface for
interconnected Markdown notebooks. These pages are built directly from the
repository's Markdown documentation, which remains the editable source.

The package, Python imports and command-line executable all use `prettynb`. The web application is a separate
repository application with the [documented deployment constraints](web.md).
See [package migration](package-migration.md) before upgrading from the old name.

```{toctree}
:maxdepth: 2
:caption: Library and command line

prettynb
tutorials
versions
package-migration
dependency-migration
web-framework-migration
settings
editing
local-search
metadata
navigation
identities
links
routes
checked-publishing
publishing-sessions
remote
publication-performance
markdown
markdown-migration
markdown-extraction
reference
prettynb_models
prettynb_commands
```

```{toctree}
:maxdepth: 2
:caption: Web application

web
vps-deployment
upgrade-web-0.5
diagnostics
backups
container-deployment
server-state
storage-extraction
assets
appearance
diagrams
code-tools
public-search
public-navigation
```

```{toctree}
:maxdepth: 1
:caption: Development and reference

pnano
building
```

The [delivery roadmap](https://github.com/wispsy/prettynb/blob/main/ROADMAP.md)
remains in the repository and its linked issue queue.
