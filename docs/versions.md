# Versions and support

The 0.14.0 release requires Python 3.14 or newer and uses `prettynb` as the
only distribution, Python package and executable. No legacy namespace aliases
or transition distribution are included. See the [namespace guide](package-migration.md)
for configuration and deployment preparation.

The [0.14 notes](release-0.14.0.md) describe publication recovery, typed properties
and current queries. The [0.13 baseline](release-0.13.0.md) records the namespace
cutover.

The [0.12 notes](release-0.12.0.md) and earlier release notes describe their
original artifacts and support contracts. [Dependency migration](dependency-migration.md)
records the established upstream stack. Optional and later features remain deferred.

The repository Markdown is the canonical documentation. The documentation
build reads that source and the current package for API signatures and CLI help.
There is one source page per topic; the [tutorial](tutorials.md) links those
contracts together. To inspect a release's historical source, select its tag in
GitHub rather than treating `main` as the installed release's reference.

The Expose API publisher is a separate repository application with its own pinned
dependencies. Its supported deployment is one Gunicorn instance with up to four workers,
one local SQLite database and explicitly owned public notebooks behind a TLS proxy. Follow [web deployment](web.md)
for the current contract. Browser sessions, private-reader access, share links, remote Markdown history,
bidirectional synchronization, browser editing, installed-wheel web packaging,
and distributed or multi-host storage are deferred. macOS protocol handlers remain unsupported.

Sphinx/MyST build tools remain documentation-only. The development checkout and
CI use Python 3.14; historical release support is recorded above.
See [building the documentation](building.md) for a clean local build.

The Read the Docs configuration is prepared, but hosted activation, a custom
domain and documentation publication require separate authorization. Repository
links remain the published documentation entry points until that work is complete.
