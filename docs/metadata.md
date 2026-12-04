# Typed note properties

A note can end with a single `## Metadata` section containing one closed fenced
`yaml`/`yml` mapping. This supports bottom-of-note metadata without moving it to
frontmatter or changing the Markdown source.

````markdown
# Research note

Tags: #research

The note body stays ordinary Markdown.

## Metadata

```yaml
status: active
priority: 2
reviewed: true
sources:
  - "[[related-note]]"
```
````

`note.properties` is a deeply immutable mapping derived from `note.current_md`.
Mappings remain read-only, lists become tuples, and scalar types remain explicit.
`note.metadata.to_dict()` returns an owned JSON-compatible copy for serialization.
The projection follows pending edits and discard; it never saves notes, creates
identities, writes an index or changes publication eligibility. References inside
property strings remain strings in this release.

Supported values are strings, decimal integers, finite decimal/exponent numbers,
`true`/`false`, nulls, lists and mappings with nonempty string keys. Dates,
leading-zero identifiers and YAML 1.1 words such as `on`/`yes` remain strings.
Duplicate keys, unsupported tags, anchors, aliases and merge keys are rejected.
This notebook-specific scalar policy does not alter other PyYAML consumers.

The section must be the final section and contain exactly one fenced mapping.
Malformed metadata raises `MetadataError` with its source path, original line and
column. A missing section exposes an empty mapping. Unterminated fences and
multiple Metadata sections are errors; headings inside code literals are ignored.

The safe Python PyYAML loader enforces limits before construction: 65,536 YAML
characters, 4,096 nodes, depth 16, 8,192 characters per scalar, 256 keys per mapping
and 256 characters per key. Decimal integers are bounded to 512 characters.
Generic Markdown parsing continues to use Parse MD and its existing limits.
PyYAML 6.0.4–6.x is the required decoder; web/core locks include the same parser.

This foundation reuses existing notebook/note identities and typed Markdown
nodes. Persistent block identities, relationship types, citation/attachment
catalogs, transclusion and a persistent incremental index remain later work.

## Read-only queries

```python
from prettynb import Notebook

notebook = Notebook("/path/to/notes")
active = notebook.query.notes(tag="research", properties={"status": "active"})
```

`notebook.query.notes()` returns a tuple of existing note objects ordered by
source path. `tag` and `tags` match the union of current inline hashtags and the
metadata `tags` string/list, case-insensitively. Every requested tag and property
must match. Property keys and string values are case-sensitive; nested lists and
mappings compare exactly. Booleans, integers and floats remain distinct, and a
missing property does not equal an explicit null. `limit` and `offset` slice the
result; the default returns all matches.

The existing `notebook.notes` mapping remains available. Queries follow staged
edits and discard without saving; call `notebook.reload()` to incorporate external
file edits. Invalid metadata or predicates raise a precise error rather than
returning partial results. Queries create no index or notebook state; persistent
incremental indexing and a broader query language remain future work.
