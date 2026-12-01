# Publication routes

Flat routes remain the default. Set `ROUTE_MODE` to `hierarchical` and enable
recursive discovery with `NOTE_NESTED: "all"` to publish
`python/Function Definitions.md` at `/python/function-definitions`.
Note UUIDs, source paths, display titles, and public routes remain distinct.

Use `PUBLICATION_ROUTES: {"研究.md": "/research"}` for an explicit route when
a source name cannot produce an ASCII slug. Each route segment accepts lowercase
ASCII letters, digits, underscores, and separating hyphens. Underscores retain
both their position and multiplicity: `__builtins__`, `_builtins`, `builtins_`,
and `builtins` have different canonical routes. Independent notebook identifiers
retain their existing lowercase letter/digit and separating-hyphen contract.
Traversal, encoded separators,
empty segments, reserved application prefixes, and duplicate canonical routes
fail before local writes or remote publication requests.

`Notebook.publication_routes()` returns a read-only preview of source paths,
identities, titles, canonical routes, candidate flat aliases, and
`legacy_collisions`. Ambiguous aliases are omitted; resolve collisions before
migrating an existing flat publication. Never infer that a flat page belongs to
a new nested source solely from its slug.

`URL_PREFIX: "/notes"` makes generated wiki links and images start at `/notes/`.
Configure the server/proxy with the same ASGI root path. The prefix has no
trailing slash; API_BASE includes the proxy prefix for remote requests.
Heading fragments use the Markdown renderer's heading-ID policy. Local HTML
exports use contained subdirectories matching their canonical routes.

`ROUTE_MODE: "namespaced"` with `NOTEBOOK_SLUG: "field-notes"` prepares
`/n/field-notes/...` routes. This is a mapping for the existing default notebook;
independent notebook ownership and grant-scoped pruning are supported when
`SERVER_NOTEBOOK` selects a registered notebook. See
[independent notebooks](web.md#independent-notebooks).

## Underscore routes and existing URLs

The development checkout preserves underscores in both flat and hierarchical
note slugs. For example, `tuts/python3/__builtins__.md` maps to
`/tuts/python3/__builtins__` in hierarchical mode. The source path, title and
identity remain distinct from the route. Markdown still interprets `__text__`
as emphasis in prose and headings; use backticks in a heading to show literal
underscores. That formatting does not rename the note.

Route previews include prior underscore-collapsed routes as candidate aliases.
They omit any alias shared by multiple notes or claimed by another canonical
route and report it in `legacy_collisions`. Review these collisions before
publishing. Separately owned notebooks retain their existing no-automatic-alias
policy.

Updating the package does not migrate a live catalog. To keep an existing URL,
set `PUBLICATION_ROUTES` explicitly, for example
`{"tuts/python3/__builtins__.md": "/tuts/python3/builtins"}`. To adopt the new
route, use the explicit server migration below with the old `previous_name`;
this preserves its identity/history and redirects. A proposed alias cannot claim
an already catalogued old route as a new publication. Checked publication stops
for that conflict until it is deliberately migrated. Do not prune the old route
to work around ownership checks.

## Server migration

The authenticated `POST /api/routes/preview` endpoint accepts up to 200 claims:
`[{"name": "python/functions", "aliases": ["/python-functions"]}]`.
It returns `valid`, actionable `conflicts`, and `dry_run: true` without writing.
Opt-in client publishing checks this endpoint before uploads. A conflict stops
publishing and pruning. Resolve ambiguous flat aliases explicitly.

To move an existing page, post its new `name` and `content` to
`/api/publishment` with `previous_name: "python-functions"`. Optional `title`
and `aliases` are independent metadata. The server preserves the existing note
UUID and revision history, retains the old canonical path as a 308 redirect,
and rejects another page's canonical route or aliases before writing blobs.
Deleting the canonical publication also disables all its aliases. Existing
legacy HTML originals remain untouched and do not reappear after restart.

Set `PRETTYNB_URL_PREFIX=/notes` before starting a server behind a prefix-stripping
proxy (or configure the equivalent ASGI root path). Use the same `URL_PREFIX`
in notebook settings and include `/notes` in `API_BASE`. Navigation settings
store application-relative paths; fixed routes, forms, asset URLs, theme cookies,
and alias redirects include the deployment prefix.
