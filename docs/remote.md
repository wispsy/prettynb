# Remote publication lifecycle

`prettynb remote` manages published content independently of rendering/uploads.
All mutating commands preview by default. Add `--apply` only after reviewing the
operation; `--dry-run` explicitly requests the default preview and cannot be
combined with `--apply`. No command silently downgrades to legacy writes.

```sh
prettynb remote list --json
prettynb remote list --deleted --json
prettynb remote diff --json --conflicts-only
prettynb remote delete tuts/c/example --dry-run
prettynb remote delete tuts/c/example --release-route
prettynb remote delete tuts/c/example --release-route --apply
prettynb remote prune --dry-run
prettynb remote move tuts/c/builtins/alignof tuts/c/builtins/_alignof
```

Names may include a leading `/` or trailing `.html`; canonical names are used
for identity selection. Aliases are never silently resolved into an operation
against a different canonical page. Reports support `--limit` (1–200) and
`--offset` on list/diff/prune. The total count and truncation flag describe the
entire selection; applying a prune covers the entire checked plan, including
entries beyond its displayed page.

`list` reads public inventory. `--deleted` also shows retained catalog identities,
visibility, history heads and lifecycle revision tokens. `diff` compares local
source/rendered hashes and route claims, using the same complete conflict report
as `publish plan`. These operations write no local or remote state.

`delete` unpublishes exactly one checked canonical page. `prune` removes only
public pages absent from local canonical and alias claims; it does not upload
modified local pages or images. Directory selection uses the existing
acknowledged-source ownership and discovery-exclusion safeguards. Pruning keeps
catalog identities, revisions and route ownership.

`delete NAME --release-route` frees the canonical URL and **all** listed aliases,
including for a publication already unpublished. Preview lists every URL affected.
A later publication can claim a freed URL with a new identity. The detached
publication's revisions and bodies remain in server storage and backups, but it
no longer appears in the route catalog. This operation requires
`checked_route_release` support on the deployed server.

`move OLD NEW` explicitly changes one catalog identity's canonical route and
retains the old URL as an alias. Public pages remain public. Deleted pages remain
deleted, allowing a later `publish apply` at the new route to restore the same
identity using freshly rendered local content. `--restore` explicitly exposes
the retained body immediately instead. Source filenames/settings must select the
new route before later publishing; a remote move does not rename local notes.

Every plan binds the selected notebook/server, current local snapshot/settings,
receipts and remote revision. Execution rechecks those bindings before writes;
HTTP preconditions reject later concurrent changes. Successful checked mutations
remove obsolete local publication receipts. Interrupted or unacknowledged writes
require a fresh inventory/catalog and plan, with no automatic mutation replay.

The library exposes the same service through `nb.remote`: `list`, `diff`,
`plan_delete`, `plan_move`, `plan_prune`, and `execute`. Plans are immutable;
`plan.preview(limit=200, offset=0)` is JSON-compatible and omits content and
credentials. Creating a plan never initializes identities or receipts.

Deleted-state inventory and moves require a server advertising `catalog_states`
and `checked_moves`. Updating the CLI package does not update a deployed server.
See [checked publishing](checked-publishing.md) for the protocol and recovery
rules, and [publication routes](routes.md) before changing existing URLs.
