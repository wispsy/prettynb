# Versions and support

Pretty Notebook requires Python 3.14 or newer. The core distribution,
Python package and executable use `prettynb`. The optional publisher
is installed with `prettynb-web` or the core package's `[web]` extra.
## Releases

| Core | User-facing changes |
| --- | --- |
| 0.19 | Checked identity reconciliation and resumable, atomic publishing sessions; Web 0.5 shares incremental index data across workers. See [upgrade Web 0.5](upgrade-web-0.5.md) and [publishing sessions](publishing-sessions.md). |
| 0.18 | Credential cutover and first-party runtime dependency closure; see [web deployment](web.md#upgrade-existing-credentials-to-web-04). |
| 0.17 | Storage and rendering cutover. |
| 0.16 | Input validation and metadata. |
| 0.15 | CLI and web runtime transition. |
| 0.14 | Publication recovery, typed properties, and queries. |
| 0.13 | Canonical package namespace; see [package migration](package-migration.md). |

Historical release documentation is available in the [source snapshot before documentation consolidation](https://github.com/wispsy/prettynb/tree/255f8c0edc2735ef2ff3a86cb8ee5de846ff8942/docs). For the appropriate documentation for an installed version, select its release tag rather than treating main as a historical reference.

The repository Markdown is the canonical documentation. The documentation
build reads that source and the current package for API signatures and CLI help.
There is one source page per topic; the [tutorial](tutorials.md) links those
contracts together. To inspect a release's historical source, select its tag in
GitHub rather than treating `main` as the installed release's reference.

The Expose API publisher is a separate installable wheel with its own runtime
dependencies. Its supported deployment is one Serve Runner pool with up to four Serve ASGI workers,
one local SQLite database and explicitly owned public notebooks behind a TLS proxy. Follow [web deployment](web.md)
for the current contract. Browser sessions, private-reader access, share links, remote Markdown history,
bidirectional synchronization, browser editing,
and distributed or multi-host storage are deferred. macOS protocol handlers remain unsupported.

Sphinx/MyST build tools remain documentation-only. The development checkout and
CI use Python 3.14; historical release support is recorded above.
See [building the documentation](building.md) for a clean local build.

The live documentation is available at [Read the Docs](https://prettynb.readthedocs.io/).
