"""Start the installed Pretty Notebook web publisher."""

import asyncio
from contextlib import closing
import getpass
import json
import os
from pathlib import Path
import secrets
import signal
import sqlite3
import sys
from tempfile import TemporaryDirectory
import warnings

from auth_crypto import hash_password
from expose_interface import CommandError, Interface, flag, option
from serve_runner import (
    DeploymentProfile, HealthPolicy, ListeningSocket, Manager, PoolConfig, Service,
    SystemdNotifier, build_runtime,
)


app = Interface("prettynb-web", description="Run the installed Pretty Notebook publisher.")


@app.program(name="reset-password")
@option("--database", required=True, help="Path to an existing site SQLite database.")
@option("--username", required=True, help="Exact username of an existing account.")
def reset_password(*, database: Path, username: str):
    """Reset one local account and revoke its sessions and scoped credentials."""
    from prettynb_web.api.passwords import password_supported

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("New password: ")
            confirmation = getpass.getpass("Repeat new password: ")
    except (EOFError, getpass.GetPassWarning) as error:
        raise CommandError("A private interactive terminal is required.") from error
    if not password_supported(password):
        raise CommandError("Use at least 12 characters and at most 72 UTF-8 bytes.")
    if password != confirmation:
        raise CommandError("Passwords do not match.")

    try:
        database_uri = database.resolve(strict=True).as_uri() + "?mode=rw"
        with closing(sqlite3.connect(database_uri, uri=True)) as connection, connection:
            row = connection.execute(
                'SELECT id, password_hash FROM "user" WHERE username=?', [username],
            ).fetchone()
            if row is None:
                raise CommandError("Account not found in the selected database.")
            updated = connection.execute(
                'UPDATE "user" SET password_hash=?, tok_uuid=? WHERE id=? AND password_hash=?',
                [hash_password(password), secrets.token_urlsafe(32), *row],
            )
            if updated.rowcount != 1:
                raise CommandError("Account changed during recovery. Retry on the stopped site.")
    except (OSError, sqlite3.Error) as error:
        raise CommandError("Could not reset the password in the selected site database.") from error
    print("Password reset. Previous sessions and scoped credentials have been revoked.")


@app.program(name="rebuild-public-index")
@option("--database", required=True, help="Path to an existing site SQLite database.")
@option("--pages", required=True, help="Path to the site's persistent pages directory.")
def rebuild_public_index(*, database: Path, pages: Path):
    """Verify current public blobs and regenerate the bounded index on a stopped site."""
    from backpack_store import AsyncSQLite, StorageError
    from prettynb_web.api.catalog import PublicationStore
    from prettynb_web.api.public_index import PublicIndex

    if database.is_symlink() or not database.is_file() or pages.is_symlink() or not pages.is_dir():
        raise CommandError("Select an existing site database and pages directory without symlinks.")

    async def rebuild():
        async with await AsyncSQLite.open(database) as connection:
            store = PublicationStore(pages, connection)
            return await PublicIndex(store).snapshot(rebuild=True)

    try:
        documents = asyncio.run(rebuild())
    except (OSError, ValueError, RuntimeError, StorageError) as error:
        raise CommandError("Public index rebuild failed. Verify the selected site, schema and retained blobs.") from error
    print(f"Verified and rebuilt {len(documents)} public publications.")


@app.program(name="clean-publishing")
@option("--database", required=True, help="Path to an existing site SQLite database.")
@option("--pages", required=True, help="Path to the site's persistent pages directory.")
@flag("--apply", help="Expire abandoned sessions and remove verified unreferenced objects.")
def clean_publishing(*, database: Path, pages: Path, apply: bool = False):
    """Preview or run one bounded cleanup pass on a stopped site."""
    from backpack_store import AsyncSQLite, StorageError
    from prettynb_web.api.catalog import PublicationStore
    from prettynb_web.api.publishing_sessions import collect_images, expire_sessions

    if database.is_symlink() or not database.is_file() or pages.is_symlink() or not pages.is_dir():
        raise CommandError("Select an existing site database and pages directory without symlinks.")

    async def clean():
        async with await AsyncSQLite.open(database) as connection:
            store = PublicationStore(pages, connection)
            expired = await expire_sessions(connection, dry_run=not apply)
            pages_report = await store.collect_orphans(dry_run=not apply)
            return {"dry_run": not apply, "expired_sessions": expired,
                    "page_objects": pages_report["orphans"], "image_objects": await collect_images(store, dry_run=not apply)}

    try:
        print(json.dumps(asyncio.run(clean()), indent=2))
    except (OSError, ValueError, RuntimeError, StorageError) as error:
        raise CommandError("Publishing cleanup failed. Verify the selected site, schema and retained blobs.") from error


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
