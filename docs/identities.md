# Stable notebook identities

`prettynb init PATH` assigns one notebook UUID and a distinct UUID to each
Markdown note. Catalog discovery includes nested and hidden Markdown outside
reserved state directories, independently of the notebook's display filters.
The filesystem determines which notes exist and where. The catalog preserves
UUIDs, the last verified source hash, and optional title, aliases, and route
metadata. The source path, display title, and publication route can change
independently of a UUID.

Opening or refreshing an initialized notebook reconciles its catalog. Ordinary
Markdown remains usable before initialization and when a catalog cannot be read.
`Notebook(..., reconcile=False)` opens an initialized notebook read-only.
`nb.refresh(reconcile=False)` refreshes its loaded notes without applying
changes. For long-running sessions, call `nb.refresh()` at the application’s
refresh boundary. Pretty Notebook starts no filesystem watcher.

## Evidence and conflicts

- An edit at an indexed path retains its UUID. A unique creation-time and
  file-ID match within the same local notebook can identify a move even when
  the contents changed or another file now occupies the old path. Filesystems
  or runtimes without creation time rely on
  exact content or a reviewed mapping. Atomic saves by another editor can
  replace the file ID.
- An unchanged source can move when its exact hash uniquely matches a missing
  identity and a current file. When the original still exists, a copy gets a
  new UUID. Distinct same-content sources can move independently when their
  local file evidence is distinct.
- Missing notes become tombstones. Returning exact content to its previous
  path restores its UUID when the match is unique. A unique off-path match
  can also restore a tombstone. An unrelated replacement gets its own UUID.
  Tombstones retain the old record and do not participate in live lookup.
- Ambiguous content or case collisions leave candidate paths available for
  discovery and out of automatic identity assignment. Review the candidates
  and choose a mapping, or explicitly declare a new independent file.
  Unrelated notes remain editable and movable. Symlinks and junctions are
  excluded from source discovery and are refused for checked writes.
- The reconciler never uses filename resemblance as evidence. On a warm
  notebook it reuses hashes for paths with unchanged filesystem signatures.
  Confirmed moves are repaired together using the
  [before-and-after link graph](links.md#external-moves).

## Preview and apply

```bash
prettynb --notebook ~/notes identity status --json
prettynb --notebook ~/notes identity reconcile
prettynb --notebook ~/notes identity reconcile --apply --expect TOKEN_FROM_PREVIEW
```

The default batch command writes nothing. Its JSON includes the plan token,
actions, conflicts, changed files, exact link replacements, and proposed
publication route mappings. New UUIDs in a preview remain provisional until
apply. `--expect` binds apply to a reviewed source and catalog snapshot.
Applying a batch with conflicts commits its safe changes and retains the
unresolved candidates in the report.

A manifest can resolve several reviewed paths in one batch. These fields
are optional.

```json
{
  "moves": {"old/draft.md": "writing/revised.md"},
  "new_paths": ["writing/independent-copy.md"],
  "replace_ids": {}
}
```

Use `--manifest decisions.json` for both preview and apply. A move source can
also be written as `id:UUID` to select a tombstone when several records share a
historical path. If an edited external move was first observed as a removal
and an addition, a reviewed mapping can name the existing destination UUID in
`replace_ids`. The displaced record becomes a tombstone. This choice is
explicit and rejects a destination whose identity has changed.

The earlier `identity reconcile OLD NEW --dry-run` syntax previews a batch
with that mapping. Omitting `--dry-run` in the two-path form retains its
explicit apply behavior.

## Python API

```python
from prettynb import Notebook

nb = Notebook.open("~/notes", reconcile=False)
plan = nb.plan_reconciliation(moves={"old/draft.md": "writing/revised.md"})
print(plan.preview())
result = nb.apply_reconciliation(plan)
print(result["operation_id"])
```

`prettynb.reconciliation.plan_reconciliation(root, *, moves=None, new_paths=(),
replace_ids=None, config=None)` and `apply_reconciliation(plan)` expose the
same operation without loading a `Notebook`. Pass notebook configuration
to preview its configured routes. The immutable plan binds its root, the
catalog bytes, and observed Markdown sources. A stale plan raises an error
and needs a fresh preview. A no-op returns `operation_id: null`.

After an automatic refresh, `nb.reconciliation_report` holds the latest
report. `nb.reconciliation_error` describes a failed automatic reconciliation.
An explicit apply preserves unrelated staged edits. Save or discard staged
edits in any source the reconciliation would change before applying.

## Migration, recovery, and forks

Version-1 catalogs load directly. The first reconciliation writes version 2
through the operation journal, retaining the notebook UUID, all note UUIDs,
and their metadata. The pre-migration catalog bytes are in the journal.
Version 2 adds tombstones and optional local file evidence. Catalog exports
preserve UUIDs and can contain private paths and display titles.

```bash
prettynb --notebook ~/notes note operations
prettynb --notebook ~/notes note recover OPERATION_ID --action resume --dry-run
prettynb --notebook ~/notes note recover OPERATION_ID --action resume
```

Link writes are checked and individually atomic. The catalog is committed last.
Use `nb.recover_reconciliation(operation_id, action="resume")` or
`action="rollback"` from Python. Rollback restores changed source text and the
catalog snapshot. For an external move, the before-state reflects where files
were when reconciliation started. See [interrupted operations](links.md#interrupted-operations)
for lock and competing-editor recovery.

Copying a notebook with metadata clones its logical identity. File evidence
is scoped to the original local root. Use `identity fork --dry-run` to preview
an independent namespace, then `identity fork` to assign new notebook and note
UUIDs and retain the exact prior index as a private backup.
