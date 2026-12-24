# Public index benchmark

From a checkout with the web dependencies installed, run
`python scripts/benchmark_public_index.py`. The default fixture creates
3,352 unique nested publications in a temporary SQLite catalog and blob
directory. Four independent SQLite connections and file locks exercise the
same coordination as the web workers. The benchmark runs in one process and
measures service and directory-view latency without HTTP transport. Each
concurrent reader waits 50 ms between reads. Peak RSS covers the whole process.

## Baseline

Captured on macOS arm64 from main `41d1c1680ee3` without CPU or memory limits.

| Workload | Read latency | Query rows | Blob stats | Parsed documents |
| --- | ---: | ---: | ---: | ---: |
| First read | 616 ms | 3,352 | 3,352 | 3,352 |
| First read on a second worker connection | 569 ms | 3,352 | 3,352 | 3,352 |
| Five warm reads | 127 ms median | 16,760 | 16,760 | 0 |
| First read after one checked edit | 563 ms | 3,352 | 3,352 | 3,352 |

The warm read median writer-lock hold was 114 ms. With 39 checked writes and
concurrent readers, the run sustained 5.17 writes/s, with a 6.08 s read p95,
4.46 s writer-lock wait p95 across all lock acquisitions, and 576 ms lock
hold p95. Peak RSS was 98.9 MiB. The fixture isolates catalog and navigation
work. The production instance adds HTTP, worker isolation, deployment hardware,
and a different notebook.

## Incremental index

Schema 7 records a catalog generation and the most recent change for each
publication identity. SQLite updates these in the same transaction as the
catalog. Workers select changed heads from one committed generation and reuse
persisted body derivatives when the digest matches. Route and title changes
reuse unchanged parsed text, tags, outlines, and links. Directory and backlink
navigation reuse the derived graph for the selected generation and URL prefix.

A routine warm read checks the generation and audits at most 16 distinct body
files per worker. A cold read checks the current body file stamps. If a stamp
differs from the persisted stamp, it verifies the body hash before using the
persisted derivative. Individual page reads verify their body hash. Unexpected
in-place changes on a running site are detected as the affected bodies are
audited. Keep the storage tree private and use a stopped-site rebuild after any
out-of-band restore or repair:

```sh
prettynb-web rebuild-public-index --database /path/to/db.sqlite3 --pages /path/to/pages
```

The rebuild verifies and reparses only current public bodies, with the same
5,000-publication and 16 MiB visible-text limits as public reads. A rebuild
failure leaves catalog history intact. Restore or repair the affected blobs
from a verified backup before rerunning.

## Constrained comparison

The baseline branch `af18280b09ed` and merged index `e8b2a2d5146b` ran on the
same private Ubuntu x86-64 host with pinned Python 3.14.11, affinity to two
CPUs, and a 1 GiB process address-space limit. Both runs used the default
3,352-note fixture, four separate SQLite connections and 39 concurrent
checked writes.

| Measure | Baseline | Incremental |
| --- | ---: | ---: |
| First cold read after loading an unindexed catalog | 826 ms | 1,065 ms |
| First read on a second worker connection | 820 ms | 179 ms |
| Warm directory read median | 96.4 ms | 1.91 ms |
| Query rows per warm read | 3,352 | 1 |
| Blob stats per warm read | 3,352 | 16 |
| HTML parses after a single edit, including its write | 3,352 | 1 |
| First directory read after that edit | 814 ms | 29.6 ms |
| Concurrent read p95 | 6.19 s | 157 ms |
| Concurrent checked writes per second | 2.62 | 8.66 |
| Concurrent lock wait p95 | 5.35 s | 2.53 s |
| Concurrent lock hold p95 | 816 ms | 230 ms |
| Peak process RSS | 95.9 MiB | 108.9 MiB |

The first cold read pays for constructing and persisting the initial entries.
The second worker reused all 3,352 parsed entries. Ordinary reads never
acquired the publication writer lock.

## Transactional HTTP workload

`python scripts/benchmark_publishing_session.py` runs a separate fixture over
HTTP against four disposable Serve Runner processes. On macOS arm64 it began
a 3,352-page and 66-image manifest in 189 ms, staged it in 19.7 seconds, and
committed it in 2.01 seconds. The four workers served 1,368 concurrent searches
with a 6.92 ms p95 and a 1.74 s maximum. Search saw either zero or all 3,352
results. The fixture also rejected an incomplete commit, resumed missing
positions, checked an image, and replayed the committed receipt.
