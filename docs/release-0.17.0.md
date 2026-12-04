# Pretty Notebook 0.17.0

Pretty Notebook 0.17.0 pairs with the `prettynb-web` 0.3 series on Python 3.14
or newer. Install via `pip install prettynb-web` or
`pip install 'prettynb[web]'`.

- The publisher uses Backpack Store 0.3.0 for SQLite connections,
  transactions and migration snapshots. Existing database tables, migration
  history, account records and saved form submissions carry forward.
- Publisher layouts and pages now use Spatial UI 0.2.0. The renderer escapes
  text and attribute values and checks URLs in the composed document.
  Published note HTML is inserted as content.
- Default web installs omit Tortoise, Jinja2 and their transitive dependencies.
  Existing passwords, sessions and script credentials retain their formats.

Before upgrading a running site, follow the
[web deployment and backup procedure](web.md) and save a stopped-site
checkpoint.
