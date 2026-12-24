#!/usr/bin/env python3
"""Qualify one full publishing session over HTTP against four disposable workers."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from threading import Event
from time import perf_counter
from unittest.mock import patch
from uuid import uuid4

from benchmark_public_index import body, timings
from prettynb._internal import http, publication_plan

ROOT = Path(__file__).resolve().parents[1]
CONTROL_WORD = "transactionalfixture"


def qualify(base, size, images):
    credentials = {"username": "owner", "password_hash": "disposable-session-fixture-password"}
    http.post(base + "/api/users", json=credentials,
              headers={"X-PRETTYNB-Bootstrap-Token": "worker-test-bootstrap-token-32-bytes"}).raise_for_status()
    token = http.post(base + "/api/token", data={"username": credentials["username"],
                      "password": credentials["password_hash"]}).json()["access_token"]
    auth = {"Authorization": "Bearer " + token}
    catalog = http.get(base + "/api/publishing/catalog", headers=auth).json()
    endpoint = base + "/api/publishing/sessions"
    session = f"{endpoint}/{uuid4()}"
    entries = []
    payloads = []
    for ordinal in range(size):
        content = body(ordinal).replace("#benchmark", "#benchmark " + CONTROL_WORD)
        rendered = publication_plan.digest(content.encode())
        entries.append({"kind": "page", "action": "put", "name": f"topics/{ordinal % 80}/note-{ordinal}",
                        "digest": rendered, "source_hash": rendered, "renderer_fingerprint": "f" * 64})
        payloads.append(content)
    for ordinal in range(images):
        name = f"fixture-{ordinal}.png"
        data = b"\x89PNG\r\n\x1a\n" + str(ordinal).encode()
        entries.append({"kind": "image", "action": "put", "name": name, "digest": publication_plan.digest(data)})
        payloads.append(data)

    started = perf_counter()
    response = http.post(endpoint, headers=auth, json={"id": session.rsplit("/", 1)[1],
                         "notebook_id": catalog["notebook_id"], "entries": entries})
    response.raise_for_status()
    begin_s = perf_counter() - started
    workers, observed, latencies = set(), [], []
    ready = Event()
    stop = Event()

    def observe():
        while not stop.is_set():
            start = perf_counter()
            response = http.get(base + "/api/search", params={"q": CONTROL_WORD}, timeout=15)
            response.raise_for_status()
            workers.add(response.headers["X-Test-Worker"])
            observed.append(response.json()["total"])
            latencies.append(perf_counter() - start)
            ready.set()
            stop.wait(0.05)

    def stage(position):
        entry = entries[position]
        path = f"{session}/{entry['kind']}s/{position}"
        if entry["kind"] == "page":
            response = http.put(path, headers=auth, json={"content": payloads[position]})
        else:
            response = http.put(path, headers=auth, files={"file": (entry["name"], payloads[position], "image/png")})
        response.raise_for_status()
        assert response.json() == {"position": position, "digest": entry["digest"]}

    with ThreadPoolExecutor(max_workers=6) as pool:
        readers = [pool.submit(observe) for _ in range(4)]
        try:
            assert ready.wait(15), "No successful public reads during staging."
            started = perf_counter()
            half = len(entries) // 2
            list(pool.map(stage, range(half)))
            pending = http.get(session, headers=auth).json()["pending"]
            assert pending == list(range(half, len(entries)))
            assert http.post(session + "/commit", headers=auth).status_code == 409
            assert all(count == 0 for count in observed)
            list(pool.map(stage, pending))
            stage_s = perf_counter() - started
            assert all(count == 0 for count in observed)
            started = perf_counter()
            result = http.post(session + "/commit", headers=auth, timeout=(5, 45))
            result.raise_for_status()
            commit_s = perf_counter() - started
            assert http.post(session + "/commit", headers=auth).json() == result.json()
            assert len(result.json()["receipt"]["entries"]) == len(entries)
        finally:
            stop.set()
        for reader in readers:
            reader.result()
    visible = http.get(base + "/api/search", params={"q": CONTROL_WORD}).json()["total"]
    assert visible == size and all(count in {0, size} for count in observed)
    if images:
        assert http.get(base + "/static/imgs/fixture-0.png").content == payloads[size]
    return {"pages": size, "images": images, "workers_observed": len(workers),
            "begin_s": round(begin_s, 3), "stage_s": round(stage_s, 3), "commit_s": round(commit_s, 3),
            "staged_objects_per_s": round(len(entries) / stage_s, 3),
            "concurrent_search": timings(latencies), "observed_result_counts": sorted(set(observed + [visible]))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size", type=int, default=3352)
    parser.add_argument("--images", type=int, default=66)
    options = parser.parse_args()
    if not 1 <= options.size <= 5000 or not 0 <= options.images <= 5000 - options.size:
        parser.error("the session accepts 1–5,000 pages and images")
    with patch.dict("os.environ", JWT_SECRET="disposable-session-benchmark-fixture-only", JWT_ALGO="HS256"):
        server = runpy.run_path(str(ROOT / "apps/web/tests/test_worker_deployment.py"))["server"]
    with TemporaryDirectory(prefix="prettynb-session-scale-") as directory, server(Path(directory)) as base:
        print(json.dumps(qualify(base, options.size, options.images), indent=2))


if __name__ == "__main__":
    main()
