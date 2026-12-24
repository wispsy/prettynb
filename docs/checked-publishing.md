# Checked publishing

For a single atomic catalog change across pages, images and prunes, use
[transactional publishing sessions](publishing-sessions.md).

The optional web server supports the authenticated `revision-1` protocol alongside
the legacy 0.9 publishing endpoints. It retains the supported one-host, local-SQLite
deployment profile and selects one explicitly granted notebook per API request.
`X-PRETTYNB-Notebook` selects a registered notebook; absent headers select `default`.
See [independent notebooks](web.md#independent-notebooks).

Read `GET /api/publishing/capabilities` to negotiate the protocol. A client may
fall back to legacy mode only when capabilities return 404; authentication,
transport, and server failures must stop publishing. Legacy mode uses timestamps
and cannot provide checked revision guarantees.

`GET /api/publishing/inventory` returns the server notebook ID, public pages, and
images. Pages include strong ETags, revisions, source and rendered SHA-256 hashes,
renderer fingerprints, aliases, and detected HTML feature flags. Legacy source
hashes and fingerprints remain unknown until replaced by a checked publication.
Files added outside the catalog after startup have no checked ETag: restart from
stable storage to import them before checked publishing.

Use `PUT /api/publishing/publication` with `name`, `content`, `source_hash`,
`rendered_hash`, and `renderer_fingerprint`; optional `title`, `aliases`, and
`previous_name` support route metadata and explicit migration. Hash exact source
bytes and UTF-8 HTML bytes with SHA-256. The server verifies the HTML digest and
stores source/fingerprint metadata with the immutable revision. Submitted IDs and
client clocks never authorize or select an update.

Creates require `If-None-Match: *`. Updates and deletes require the inventory's
strong `If-Match` ETag. A successful write returns its committed ETag and revision.
Delete with `DELETE /api/publishing/publication/{canonical-name}`; omit `.html`.
Recreating a deleted page keeps its history and produces a different ETag.

Missing preconditions return 428; unsupported or conflicting precondition headers
return 400. Stale representations return 412. Route/alias collisions return 409.
Refresh and review a new plan after a conflict. Publication comparison and head
selection occur inside the same SQLite transaction. Failed writes preserve the
previous head; complete unreferenced blobs remain eligible for orphan collection.

Images use `PUT /api/publishing/image` with the existing bounded multipart `file`
format and the same create/update preconditions. Inventory hashes and image ETags
describe exact bytes. Legacy and checked uploads share a process lock around
comparison and atomic replacement. Existing image validation and size bounds
apply. Inventory responses and every publishing API response use `no-store`.

## Local plans

`nb.publication_plan()` returns a bounded JSON-compatible dry-run. Its default
`mode="auto"` negotiates checked publishing and falls back only for a capabilities
404. Use `mode="checked"` to require the revision protocol or `mode="legacy"` to
explicitly use the 0.9 timestamp preview. Authentication, malformed capabilities,
and transport/server errors never trigger a downgrade.

`nb.prepare_publication()` returns an immutable checked plan. It binds the local
root, optional notebook UUID, identity metadata, exact source snapshots, server
notebook UUID, target URL, renderer fingerprint, and expected ETags. Passing
`mode="auto"` or `"legacy"` may return `None`, indicating a legacy server.
`plan.preview(limit=200)` omits source/HTML/image bodies and credentials.

Checked plans compare SHA-256 hashes of exact Markdown and image bytes, the actual
UTF-8 rendered HTML, and a fingerprint of renderer versions, code, and settings.
Changed timestamps alone do not publish. Changed bytes, renderer settings, link
resolution, titles, and new aliases can require an update. Remote pages are
preserved unless `prune=True`; missing checked revisions and route collisions
produce explicit conflicts. `refresh_images=True` explicitly resends matching
images. Image signatures and size limits are validated before mutation.

Each planning, execution-validation, local-export, or legacy-upload batch lazily
shares one read-only notebook graph and source-path lookup across its renderers.
A later batch builds a fresh snapshot; standalone rendering also sees current
notebook state. Route aliases use indexed ownership checks rather than comparing
every route with every other route.

Publication planning checks discovery, exact source bytes, and identity metadata
before reusing loaded notes. External additions, removals, and content changes
refresh the notebook; timestamps alone never authorize reuse. Planning checks the
source set again after rendering, including files added during the operation.

The publication CLI reports loading, remote reads, route validation, rendering
counts, and completion on stderr, including when `publish plan --json` sends the
plan to stdout. Redirect stderr separately if saving a JSON plan. Library calls
are silent by default; pass `progress=callback` to the planning or publishing
methods to receive `(phase, completed, total)` events. Progress does not weaken
validation or authorize writes.

Planning reuses rendered HTML when exact source hashes, the renderer fingerprint,
and wiki-link resolution dependencies still match. Adding a formerly missing
target, changing ambiguity, identity aliases, routes or publication eligibility
invalidates the affected page. Unrelated note body edits do not invalidate its
links. The cache is bounded to 10,000 entries and 32 MiB with oldest entries
evicted first. Preview calls only populate memory; successful checked execution
saves private derived HTML in `.prettynb/render-cache.json` for the next process.
Execution independently renders every local page before remote writes, so cached
HTML cannot bypass immutable-plan verification. Invalid, oversized, obsolete or
symlinked cache files are ignored. The cache can be deleted without losing
receipts or source data; cache-write failures do not fail successful publication.
Notebook Git commands and generated ignore rules exclude this derived cache and
its temporary files.

Planning reads capabilities, inventory, and the non-mutating route preview. It
does not create identities, sync receipts, output directories, or remote content.
The legacy preview retains its timestamp limits and cannot promise checked writes.

## Directory selection

Use `directory="python"` with the planning or publishing methods, or pass
`--directory python` to `publish plan`, `publish apply`, or `publish apply --local`:

```bash
prettynb --notebook ~/notes publish plan --directory python --mode checked --json
prettynb --notebook ~/notes publish apply --directory python --mode checked
```

The directory is relative to the notebook root and must already exist inside it.
Selection uses discovered notes, so configure `NOTE_NESTED="recurs"` or `"all"`
to discover nested sources. Links and local route collisions retain the full
discovered notebook context; only selected pages and their images are rendered
and submitted. The plan binds its directory and discovery policy for execution.
Directory selection requires checked publishing and cannot fall back to legacy.

Remote pages outside the selection are preserved. With `--prune`, a directory
plan may delete only pages whose previous successful receipt records a source
inside that directory. This also handles custom routes. Unknown ownership and
older receipts lacking a source path preserve the remote page. Excluded sources
remain preserved even when they lie inside the selected directory. Configuring
`NOTE_EXCLUDE` refuses pruning without a directory selection, so temporarily
omitting a large directory cannot authorize deleting its published pages.

See [publication performance](publication-performance.md) for measurements and
cache behavior.

## Execution and recovery

`nb.execute_publication(plan)` revalidates the plan's root, target, notebook,
settings, identities, every Markdown source, images, rendered output, saved
checkpoint, and remote heads before writing. Images upload before pages. Every
mutation uses its planned strong ETag or a create-only precondition. The client
stops after any error and performs explicit pruning only after all uploads succeed
and the local snapshot is checked again.

`nb.post_commits_to_web_api()` negotiates and executes a fresh plan. Its
`stage_only=True` option returns a read-only preview. Remote pages remain preserved
by default. Receipts live in private `.prettynb/sync.json`, grouped by target and server
notebook identity. Each successful action is recorded by atomic replacement under
a short exclusive local write lock; failed actions never get successful receipts.
Successful no-op execution can adopt matching remote representations. Dry-run
does not write this state.
New page receipts also record the notebook-relative source path for scoped
pruning; existing receipts remain readable and gain it on successful execution.

After partial success, retry with a fresh plan. Matching acknowledged content is
skipped. A committed write whose response or local checkpoint was lost can also be
recovered from matching source/rendered/fingerprint hashes in the authoritative
inventory. Review interrupted `.prettynb/sync.lock` files before retrying; do not remove
a lock belonging to a live write. Corrupt state, changed notebook identity, or a
different server notebook requires review of the target's checkpoint entry.

Remote edits or deletes since the last receipt become plan conflicts. Review
`nb.publication_plan()` before explicitly choosing `accept_remote=True` to publish
against the current remote versions. This choice still requires fresh checked
ETags and never bypasses concurrent-write protection. A newly appearing remote
page after a plan was prepared also requires replanning. Shared ownership and
shared pruning remain outside this protocol until PUB-04.

The CLI supports `--mode auto|checked|legacy` on `publish plan`, `publish apply`,
and `publish apply --local`. Preview with `prettynb publish plan --json --mode checked --prune`;
publish with `prettynb publish apply --mode checked`. After reviewing a remote conflict,
`--accept-remote` selects its current checked versions. `--prune` is always explicit
and requires sole ownership of the target's page namespace. Legacy mode retains
its 0.9 timestamp and concurrency limits.

## Complete conflict reports

Checked previews include action totals and `conflict_count` for the entire plan.
Text staging summarizes the plan and shows up to 20 actionable entries with
reasons. Read every conflict using `publish plan --json --conflicts-only`, then
advance `--offset` by `--limit` (1–200) until `truncated` is false. Filtering
precedes pagination, so conflicts after the first 200 publications remain visible.

Route previews preserve bounded, credential-redacted server diagnostics. Servers
advertise `route_segments: "ascii-underscore-1"`; older servers rejecting
underscores receive an explicit update diagnostic. Updating the client or clearing
notes, receipts or public pages does not update a deployed server's validator.

## Checked route moves and deleted publications

Pruning unpublishes a page and retains its catalog identity, revisions and owned
routes. Public inventory can therefore be empty while old routes remain reserved.
`GET /api/publishing/catalog` exposes public/deleted states for the selected
notebook, including a strong `state_etag` that changes on deletion and movement.
The capabilities flags `catalog_states` and `checked_moves` advertise this API.

Preview an explicit `previous_name` claim at `/api/routes/preview`, then send
`POST /api/publishing/move` with `previous_name`, destination `name`, and the
source catalog token in `If-Match`. Both names omit `.html` and leading `/`.
The move retains identity, original body and hash metadata, appends a revision,
and preserves the old canonical route as an alias. Existing aliases and other
identities cannot be stolen. A stale token fails with 412 before mutation.

Moving a deleted entry keeps it deleted. A later checked publication at its new
canonical name restores that same identity with newly rendered local content.
Alternatively, explicit `restore: true` re-exposes the retained body immediately;
this is a separate author choice. Never release tombstone ownership merely to
make a new publication claim its URLs. Older servers require an update before
these operations are available; ordinary publication does not infer a migration.
