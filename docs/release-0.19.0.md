# Pretty Notebook 0.19.0 and Pretty Notebook Web 0.5.0

Both packages require Python 3.14 or newer. Web 0.5 requires core 0.19.
Install the matching pair with `python -m pip install "prettynb[web]==0.19.0"`.

- Core includes checked batch identity reconciliation, graph-based wikilink
  repair, automatic reconciliation on open and refresh, retained tombstones,
  and reviewed remote route moves.
- Core adds explicit, resumable publishing sessions through the CLI and Python.
  Review the same checked plan as before and commit a complete manifest after
  its content has staged. Existing checked publishing stays compatible with
  older servers.
- Web persists the public index and shares revision-aware derivatives across
  workers. Search, outlines, backlinks, directories, and tag views follow the
  same committed catalog. Changed heads invalidate only their own parsed
  entries.
- Web adds atomic commit for checked pages, redirects, images and prunes.
  Incomplete uploads leave the previous public generation available. Expired
  sessions and orphaned staged objects have bounded cleanup.

See the [publishing session API and examples](publishing-sessions.md),
[benchmark results](public-index-benchmark.md), and
[Web 0.5 upgrade and rollback runbook](upgrade-web-0.5.md).
