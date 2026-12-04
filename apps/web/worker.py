"""Serve one inherited listener and report readiness after ASGI startup."""

import asyncio
import json
import os
from pathlib import Path
import signal
import sys
import time

from serve_asgi import Config, Listener, Server

from prettynb_web.native_requests import BODY_LIMIT


async def serve(application):
    descriptor = int(os.environ["SERVE_LISTEN_FDS"])
    heartbeat = Path(os.environ["SERVE_HEARTBEAT_PATH"])
    server = Server(application, Config(
        lifespan="on", max_body_bytes=BODY_LIMIT, timeout_lifespan=30,
        timeout_shutdown=30, trusted_proxies=("127.0.0.1",),
    ), listener=Listener(fd=descriptor))
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, server.shutdown)

    async def report():
        await server.started.wait()
        temporary = heartbeat.with_suffix(".tmp")
        while server.status.ready:
            temporary.write_text(json.dumps({"timestamp": time.monotonic(), "ready": True}), encoding="utf-8")
            temporary.replace(heartbeat)
            await asyncio.sleep(0.25)

    serving = asyncio.create_task(server.serve())
    reporting = asyncio.create_task(report())
    try:
        done, _ = await asyncio.wait((serving, reporting), return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        server.shutdown()
        reporting.cancel()
        await asyncio.gather(reporting, return_exceptions=True)
        await serving


if __name__ == "__main__":
    asyncio.run(serve(sys.argv[1]))
