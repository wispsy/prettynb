"""Start the installed Pretty Notebook web publisher."""

import asyncio
import os
import signal
import sys
from tempfile import TemporaryDirectory

from expose_interface import CommandError, Interface, option
from serve_runner import (
    DeploymentProfile, HealthPolicy, ListeningSocket, Manager, PoolConfig, Service,
    SystemdNotifier, build_runtime,
)


app = Interface("prettynb-web", description="Run the installed Pretty Notebook publisher.")


@app.program(name=None)
@option("--port", help="Listen on this loopback TCP port.")
@option("--workers", help="Run one to four workers sharing the configured SQLite database.")
def serve(*, port: int = 8000, workers: int = 4):
    if not 1 <= workers <= 4 or not 1024 <= port <= 65535:
        raise CommandError("Use 1–4 workers and a port from 1024 to 65535.")
    if not os.environ.get("PRETTYNB_DATA_DIR"):
        raise CommandError("Set PRETTYNB_DATA_DIR to a writable directory for persistent site data.")
    try:
        result = asyncio.run(run_server(port, workers))
    except (OSError, RuntimeError) as error:
        raise CommandError("The web server could not start; check the loopback port and private site settings.") from error
    if result:
        raise CommandError("The web server stopped after a worker failure.")


async def run_server(port, workers, *, application="prettynb_web.main:api"):
    with TemporaryDirectory(prefix="prettynb-workers-") as runtime:
        service = Service(
            "web", (sys.executable, "-m", "prettynb_web.worker", application),
            health=HealthPolicy(kind="heartbeat", path=f"{runtime}/{{worker_id}}.json", startup_grace=30),
            restart="on-failure", timeout_start=35, timeout_stop=65,
        )
        profile = DeploymentProfile(Manager([service]), pool=PoolConfig("web", workers, 4, 40))
        listener = ListeningSocket.tcp(port=port)
        try:
            pool = build_runtime(profile, listeners=(listener,), notifier=SystemdNotifier.from_environment())
            return await supervise(pool)
        finally:
            listener.close()


async def supervise(pool):
    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    signals = (signal.SIGINT, signal.SIGTERM)
    for sig in signals:
        loop.add_signal_handler(sig, stop.set)
    serving = asyncio.create_task(pool.run())
    stopping = asyncio.create_task(stop.wait())
    try:
        completed, _ = await asyncio.wait((serving, stopping), return_when=asyncio.FIRST_COMPLETED)
        if serving in completed:
            return serving.result()
        return 0
    finally:
        stopping.cancel()
        await pool.close()
        await asyncio.gather(serving, stopping, return_exceptions=True)
        for sig in signals:
            loop.remove_signal_handler(sig)


main = app.main

if __name__ == "__main__":
    main()
