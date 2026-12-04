"""Start the installed Pretty Notebook web publisher."""

import os
import sys
from pathlib import Path

from expose_interface import CommandError, Interface, option


app = Interface("prettynb-web", description="Run the installed Pretty Notebook publisher.")


@app.program(name=None)
@option("--port", help="Listen on this loopback TCP port.")
@option("--workers", help="Run one to four workers sharing the configured SQLite database.")
def serve(*, port: int = 8000, workers: int = 4):
    if not 1 <= workers <= 4 or not 1024 <= port <= 65535:
        raise CommandError("Use 1–4 workers and a port from 1024 to 65535.")
    if not os.environ.get("PRETTYNB_DATA_DIR"):
        raise CommandError("Set PRETTYNB_DATA_DIR to a writable directory for persistent site data.")
    executable = Path(sys.executable).with_name("gunicorn")
    arguments = [str(executable), "prettynb_web.main:api", "--no-control-socket",
                 "--workers", str(workers), "--worker-class", "uvicorn_worker.UvicornWorker",
                 "--bind", f"127.0.0.1:{port}", "--forwarded-allow-ips", "127.0.0.1",
                 "--timeout", "30", "--graceful-timeout", "30", "--access-logfile", "-"]
    os.execv(executable, arguments)


main = app.main
