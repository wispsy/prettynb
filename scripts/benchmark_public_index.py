#!/usr/bin/env python3
"""Measure disposable public-index and checked-write workloads over shared SQLite."""

import argparse
import asyncio
from collections import Counter
from contextlib import AsyncExitStack
import json
import os
from pathlib import Path
import platform
import resource
import statistics
import tempfile
from time import perf_counter
from unittest.mock import patch

from backpack_store import AsyncSQLite
from prettynb_web.api import catalog, public_index
from prettynb_web.api.process_lock import ProcessLock
from prettynb_web.api import public_navigation


class MeasuredLock(ProcessLock):
    def __init__(self, path, samples):
        super().__init__(path)
        self.samples = samples

    async def __aenter__(self):
        waiting = perf_counter()
        await super().__aenter__()
        self.acquired = perf_counter()
        self.samples["wait"].append(self.acquired - waiting)
        return self

    async def __aexit__(self, *exception):
        self.samples["held"].append(perf_counter() - self.acquired)
        await super().__aexit__(*exception)


def timings(samples):
    if not samples:
        return {"count": 0}
    ordered = sorted(samples)
    return {
        "count": len(samples),
        "median_ms": round(statistics.median(samples) * 1000, 3),
        "p95_ms": round(ordered[(len(ordered) * 95 - 1) // 100] * 1000, 3),
        "max_ms": round(ordered[-1] * 1000, 3),
    }


def body(ordinal, revision=1):
    return (
        f'<h2 id="note-{ordinal}">Note {ordinal}</h2><p>#public #benchmark '
        f'Revision {revision}. <a href="/topics/0/note-0">First topic</a></p>'
        '<img src="/images/example.png" alt="Fixture image">'
        f'<p>{"Example notebook content for the public index. " * 25}</p>'
    )


async def run(root, size, workers, writes):
    with patch.dict(os.environ, JWT_SECRET="disposable-public-index-fixture-only", JWT_ALGO="HS256"):
        from prettynb_web.api import schema

    counts = Counter()
    samples = {"wait": [], "held": []}
    database = root / "catalog.sqlite3"
    pages = root / "pages"
    pages.mkdir()
    def name(ordinal):
        return f"topics/{ordinal % 80}/note-{ordinal}"

    async with AsyncExitStack() as stack:
        stores = []
        for _ in range(workers):
            connection = await stack.enter_async_context(await AsyncSQLite.open(database))
            if not stores:
                await schema.migrate(connection, database)
            store = catalog.PublicationStore(pages, connection, lock=MeasuredLock(root / "lock", samples))
            await store.start()
            stores.append(store)

        # Seed through the catalog's revision writer in one transaction. The
        # measured workload below uses the ordinary checked publication path.
        seed = stores[0]
        async with seed.database.transaction() as transaction:
            for ordinal in range(size):
                content = body(ordinal)
                digest = await asyncio.to_thread(catalog._write_blob, seed.blobs, content)
                await seed._create(transaction, name(ordinal), [(digest, content, "2026-01-01T00:00:00+00:00")])

        revisions = [catalog.publication_etag(await seed._note(name(ordinal))) for ordinal in range(writes)]
        indexes = [public_index.PublicIndex(store) for store in stores]
        stat = Path.stat
        lstat = Path.lstat
        fetch = AsyncSQLite.fetch_all
        parse = public_index._VisibleText.feed

        def count_stat(path, *args, **kwargs):
            if path.parent == seed.blobs and path.suffix == ".html":
                counts["blob_stats"] += 1
            return stat(path, *args, **kwargs)

        def count_lstat(path, *args, **kwargs):
            if path.parent == seed.blobs and path.suffix == ".html":
                counts["blob_stats"] += 1
            return lstat(path, *args, **kwargs)

        async def count_rows(connection, sql, *args, **kwargs):
            rows = await fetch(connection, sql, *args, **kwargs)
            if "prettynb_" in sql:
                counts["query_rows"] += len(rows)
            return rows

        def count_parse(parser, html):
            counts["parsed_documents"] += 1
            return parse(parser, html)

        async def read(index):
            started = perf_counter()
            documents = await index.snapshot()
            if hasattr(public_navigation, "navigation_for"):
                navigation = await public_navigation.navigation_for(index, documents)
            else:
                navigation = await asyncio.to_thread(public_navigation.PublicNavigation, documents)
            assert navigation.directory()["total"] and len(documents) == size
            return perf_counter() - started

        async def write(store, ordinal):
            await store.publish(name(ordinal), body(ordinal, 2), checked=True, expected_etag=revisions[ordinal])

        def phase(elapsed):
            result = {
                "read": timings(elapsed),
                **{key: counts[key] for key in ("query_rows", "blob_stats", "parsed_documents")},
                "lock_wait": timings(samples["wait"]),
                "lock_held": timings(samples["held"]),
            }
            counts.clear()
            for sample in samples.values():
                sample.clear()
            return result

        phase([])
        with patch.object(Path, "stat", count_stat), patch.object(Path, "lstat", count_lstat), \
                patch.object(AsyncSQLite, "fetch_all", count_rows), \
                patch.object(public_index._VisibleText, "feed", count_parse):
            results = {"cold": phase([await read(indexes[0])])}
            results["second_worker"] = phase([await read(indexes[1])])
            results["warm"] = phase([await read(indexes[0]) for _ in range(5)])
            await write(seed, 0)
            results["single_write"] = phase([])
            results["single_edit"] = phase([await read(indexes[0])])
            read_samples = []
            remaining = asyncio.Event()

            async def publish(worker):
                for ordinal in range(worker + 1, writes, workers):
                    await write(stores[worker], ordinal)

            async def observe(index):
                while not remaining.is_set():
                    read_samples.append(await read(index))
                    await asyncio.sleep(0.05)

            started = perf_counter()
            async with asyncio.TaskGroup() as group:
                for index in indexes:
                    group.create_task(observe(index))
                try:
                    async with asyncio.TaskGroup() as publishers:
                        for worker in range(workers):
                            publishers.create_task(publish(worker))
                finally:
                    remaining.set()
            elapsed = perf_counter() - started
            results["concurrent"] = {**phase(read_samples), "writes": writes - 1,
                                     "elapsed_s": round(elapsed, 3),
                                     "writes_per_s": round((writes - 1) / elapsed, 3)}

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    affinity = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else None
    return {"notes": size, "worker_connections": workers, "platform": platform.platform(),
            "affinity_cpus": affinity, "peak_rss_mib": round(peak / (1024**2 if platform.system() == "Darwin" else 1024), 1),
            "phases": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, default=3352)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--writes", type=int, default=40)
    parser.add_argument("--constrain", action="store_true", help="Limit Linux runs to two CPUs and 1 GiB of address space.")
    options = parser.parse_args()
    if not 2 <= options.workers <= 4 or not 2 <= options.writes <= options.size <= 5000:
        parser.error("use 2–4 workers and 2 <= writes <= size <= 5000")
    if options.constrain:
        if not hasattr(os, "sched_getaffinity") or len(available := sorted(os.sched_getaffinity(0))) < 2:
            parser.error("--constrain requires Linux and at least two available CPUs")
        os.sched_setaffinity(0, available[:2])
        resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    with tempfile.TemporaryDirectory(prefix="prettynb-index-") as directory:
        result = asyncio.run(run(Path(directory), options.size, options.workers, options.writes))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
