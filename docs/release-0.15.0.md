# Pretty Notebook 0.15.0

Python 3.14 or newer is required.

- Use `prettynb publish plan`, `publish apply`, `publish render`,
  `publish settings`, and `publish favicon` for publication. Use `--local`
  on plan or apply to select the local server. Human-readable action labels
  use terminal colors. Redirected and JSON reports stay plain.
- `prettynb remote delete NAME --release-route` previews releasing the
  canonical URL and all aliases. Review that list before adding `--apply`.
  Released URLs are reusable, while the detached publication's revisions
  stay in server storage. This requires an updated publisher and is
  independent of ordinary unpublish and prune.
- Install the publisher with `pip install prettynb-web` or
  `pip install 'prettynb[web]'`. Both select the separate web wheel.
  `prettynb-web 0.1.0` runs up to four coordinated Serve ASGI workers
  supervised by Serve Runner. See [web deployment](web.md).

For an existing server, take a complete, verified stopped-site backup before
changing the application and launcher. An in-place schema downgrade is
unsupported. Restore the version-matched backup with the prior deployment
when rolling back. The new launcher still uses the existing one-host SQLite
profile behind a TLS reverse proxy.
