# prettynb 0.14.0

PrettyNB 0.14.0 repairs checked publication recovery, adds explicit remote
lifecycle commands, and introduces typed note properties with read-only queries.
It also includes the link/routing and publication performance improvements merged
since the 0.13.0 baseline. Python 3.14 or newer is required.

```sh
python -m pip install prettynb==0.14.0
prettynb remote --help
```

## Checked publication and recovery

- Complete action/conflict totals, pageable conflict-only reports, and specific,
  redacted server diagnostics. Older servers rejecting underscores receive a
  useful upgrade message instead of a generic collision.
- Explicit remote list/diff/move/delete/prune commands. Mutations preview by
  default and require `--apply`; prune manages remote-only content without
  uploading local changes.
- Public/deleted catalog inventory and checked lifecycle revision tokens. Moves
  preserve publication identity, history, hashes and aliases. A moved tombstone
  stays unpublished until fresh local publication or explicit `--restore`.
- Stale state, changed local snapshots, invalid catalogs and conflicting owners
  stop before mutation. Successful receipts advance only after verified results;
  uncertain writes have no automatic replay.

See [remote lifecycle](remote.md) and [checked publishing](checked-publishing.md).

## Typed note properties

A terminal `## Metadata` section containing one fenced YAML mapping exposes
immutable `note.properties`. Queries such as
`nb.query.notes(tag="research", properties={"status": "active"})` use current
loaded/pending values without replacing the existing notes mapping or writing an
index. Source paths and original Markdown remain authoritative.

The bounded safe PyYAML decoder retains explicit scalar types, rejects duplicate
keys/unsafe structures, and reports source positions. Dates, leading-zero IDs
and YAML 1.1 words retain string identity. PyYAML 6.0.4–6.x is the new runtime
requirement; existing runtime dependency versions are unchanged.
See [metadata and queries](metadata.md).

## Rendering, routes and scale

- Source-relative, sibling-hub and ancestor wiki links resolve consistently;
  escaped wiki aliases work inside Markdown tables and moves retain targets.
- Canonical routes preserve leading, trailing and repeated underscores.
  Candidate prior URLs become aliases only when ownership is unambiguous.
- Publication batches share graph/route work, reuse dependency-checked rendered
  HTML, report progress, and support directory selection/discovery exclusions
  with scoped prune safeguards.
- Code backgrounds extend across long scrollable lines, and narrow layouts
  retain horizontal scrolling inside code blocks.

See [routes](routes.md), [links](links.md), [publication performance](publication-performance.md)
and [code presentation](code-tools.md).

## Existing server and URL upgrades

Installing the client package does not update a deployed server. Update the
separate repository deployment before using underscore routes, deleted-state
inventory or checked moves. Current route-generation defaults are retained;
there is no silent switch to exact case/Unicode path mapping.

An empty public inventory does not imply an empty catalog. Pruning retains old
identities and URL ownership. Review `remote list --deleted`, then explicitly
move each intended identity to its reviewed destination before republishing new
routes. Do not erase receipts, release another identity's aliases or prune
history to work around a conflict. Back up complete code/data/configuration for
an actual server upgrade; publication of this package does not activate a site.

Web packaging, a separately versioned TUI, plugin contracts, broader CLI design,
stable block identities and the remaining knowledge model are reserved for the
v0.15 discussion. Browser sessions, private readers, remote Markdown history and
bidirectional source synchronization retain their separate roadmap scopes.

The [release issue](https://github.com/wispsy/prettynb/issues/246) records final
source, CI, publication and registry verification.
