# Publication performance

Checked publishing validates the notebook, remote inventory, route claims and
exact source/rendered hashes before showing its plan. `prettynb commit-stage`
reports those phases and rendering counts on stderr; `--json` keeps the plan on
stdout. A busy render should therefore remain distinguishable from a remote
request. Library calls can supply a structured progress callback.

Publication batches share one lazy graph and source-path lookup. Route-alias
ownership uses indexed lookups. Clean parsed sources are reused after exact-byte,
identity and discovery checks. Rendered HTML is reused only when its source,
renderer fingerprint and link-resolution dependencies still match. Successful
execution saves an optional bounded cache, while planning remains read-only and
execution independently verifies rendered output. See [checked publishing](checked-publishing.md).

For smaller publication batches, use `--directory PATH`. To avoid loading an
unneeded subtree, configure `NOTE_EXCLUDE`, for example `["tuts"]`, together with
the appropriate `NOTE_NESTED` mode. Directory selection retains full discovered
link context. Exclusions skip Markdown reads in discovery and graph construction.
Neither feature silently authorizes pruning; see [directory selection](checked-publishing.md#directory-selection)
and [settings](settings.md).

## Reproduce the measurements

From an installed checkout:

```bash
python scripts/benchmark_publication.py --check
python scripts/benchmark_publication.py --sizes 1000 --check
```

The script creates disposable synthetic notebooks with one publication per ten
notes. Every note has a heading and a wiki link to another note. It measures load
time, cold planning and warm planning against simulated capabilities, inventory
and route-preview responses. Warm inventory matches the cold plan, and the cache
is retained in memory. Markdown opens, graph builds and renderer calls are
counted. `--check` verifies structural bounds rather than machine-specific timing
thresholds. CI runs the 1,000-note case.

## Local results, 2026-12-01

Single samples on macOS 27.2.1 ARM64 with Python 3.14.7:

| Notes | Publications | Initial load | Cold plan | Warm plan | Markdown reads per plan |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 100 | 0.099 s | 0.248 s | 0.219 s | 3,000 |
| 3,000 | 300 | 0.297 s | 0.727 s | 0.680 s | 9,000 |
| 10,000 | 1,000 | 1.023 s | 2.515 s | 2.344 s | 30,000 |
| 50,000 | 5,000 | 6.019 s | 18.004 s | 14.320 s | 150,000 |

Every plan built one graph. Cold rendering processed each publication once;
warm plans rendered zero pages. Exact-byte checks and graph discovery still read
the notebook, so a cache hit does not eliminate linear source verification.

The same instrumented 1,000-note fixture against the previous main revision,
`7c515e3c8230b1699cc0f01a98c44e3e99d03c1a`, took 6.208 s cold and 6.071 s warm.
Each plan built 100 graphs, rendered 100 pages and opened Markdown 103,000 times.
Larger original-version baselines were not run. A separate uninstrumented
1,000-note sample measured 4.972 s before the graph fix and 0.264 s after it.

These synthetic measurements include file-read instrumentation overhead and
exclude real network latency, images, uploads, receipt persistence and server
work. Larger fixtures also include filesystem and scheduling variation. The
structural improvement is one graph and a linear number of source reads per
plan; cache hits avoid rendering without bypassing source or execution checks.
