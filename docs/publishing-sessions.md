# Transactional publishing sessions

A session keeps the public notebook on one committed generation while pages and
images transfer. Begin records a reviewed manifest and the server notebook UUID.
Stage sends only the missing content. Commit rechecks every precondition and
publishes the entire manifest, including selected prunes and redirects, in one
SQLite transaction.

## CLI

```sh
prettynb --notebook /path/to/notebook publish plan --mode checked --json
prettynb --notebook /path/to/notebook publish begin
prettynb --notebook /path/to/notebook publish stage SESSION_UUID
prettynb --notebook /path/to/notebook publish status SESSION_UUID
prettynb --notebook /path/to/notebook publish commit SESSION_UUID
```

Review every preview page using `--limit` and `--offset`. Pass the same scope
options to `plan` and `begin`. Add `--prune` only after reviewing the proposed
deletions. A directory-scoped prune still requires the recorded local ownership
receipts. Record the session UUID printed by `begin`. After a lost begin response,
retry with `begin --session SESSION_UUID` or check `status`. After an interrupted
upload, repeat `stage` with the same UUID. When a server reports a stale
precondition or the local source snapshot has changed, abort the session and
review a fresh manifest.

```sh
prettynb --notebook /path/to/notebook publish abort SESSION_UUID
```

Abort discards pending changes. The server expires an open session after
24 hours without a new staged object and retains committed or aborted results
for seven days. Repeating commit returns the stored receipt during that period.
Local receipts are replaced atomically after the server confirms commit.
The existing `publish apply` and checked single-publication interfaces remain
available for older installations. The session commands require a server
advertising `publishing_sessions: "session-1"`.

## Python

```python
from prettynb import Notebook

notebook = Notebook.open("/path/to/notebook")
plan = notebook.prepare_publication()
print(plan.preview())

session = notebook.publication_session()
print(session.id)
session.begin(plan)
session.stage(plan)
assert session.status()["pending"] == []
receipt = session.commit()
```

Reopen a session with `notebook.publication_session(session_id)`. The private
local journal retains reviewed manifest metadata and source bindings.
`stage()` reconstructs the plan from the current notebook and checks its
manifest digest before uploading. Supply the original validated plan when
available. A new commit after a lost response returns the same remote receipt.

## HTTP

Send the bearer credential and the same `X-PRETTYNB-Notebook` as in checked
publishing. The [OpenAPI document](../apps/web/openapi.json) defines wire types.

| Operation | Request |
| --- | --- |
| Begin or repeat begin | `POST /api/publishing/sessions` |
| Read pending positions or final receipt | `GET /api/publishing/sessions/{session}` |
| Stage an HTML body | `PUT /api/publishing/sessions/{session}/pages/{position}` |
| Stage an image as multipart form data | `PUT /api/publishing/sessions/{session}/images/{position}` |
| Commit the manifest | `POST /api/publishing/sessions/{session}/commit` |
| Abort an open session | `DELETE /api/publishing/sessions/{session}` |

Positions are zero-based indices in the manifest. The client supplies a UUID
for retrying begin and binds the manifest to the server notebook UUID. Each
existing page supplies its remote UUID, revision, strong ETag, and current
rendered hash. Assign `previous_name` on a page `put` to move that identity and
retain its earlier routes as aliases. An explicit `restore` uses the state
ETag instead of the public ETag. A `delete` retains revision history and
tombstones the public routes. Image and page `check` entries bind reviewed
unchanged content to the same commit.

The manifest accepts at most 5,000 entries and 1 GiB of staged bytes. Stage
verifies each upload against its reviewed digest and can accept the same
upload again. Open sessions are private to the author and the selected
notebook. The public index and image pointers change in the same database
transaction as the publication heads. No timer commits a session.
