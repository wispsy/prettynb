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
