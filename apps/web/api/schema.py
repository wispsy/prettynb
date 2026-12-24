"""Ordered SQLite upgrades with private, consistent pre-migration backups."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path

from backpack_store import SnapshotError, snapshot_sqlite

from .catalog import CATALOG_SCHEMA, RELEASED_ROUTES_SCHEMA
from .permissions import PERMISSION_SCHEMA
from .notebooks import OWNERSHIP_SCHEMA
from .operation_logs import OPERATIONS_SCHEMA
from .public_index import PUBLIC_INDEX_SCHEMA
from .publishing_sessions import SESSION_SCHEMA

from prettynb._internal.web_state import (
    CURRENT_VERSION, BASE_COLUMNS, CATALOG_COLUMNS, MIGRATION_NAMES,
    PERMISSION_COLUMNS, PUBLIC_INDEX_COLUMNS, SESSION_COLUMNS,
)
BASE_SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS "user" (
        "id" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
        "username" VARCHAR(50) NOT NULL UNIQUE,
        "password_hash" VARCHAR(128) NOT NULL,
        "tok_uuid" TEXT NOT NULL
    )''',
    '''CREATE TABLE IF NOT EXISTS "formsubmission" (
        "id" INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
        "form_name" VARCHAR(64) NOT NULL,
        "payload" JSON NOT NULL,
        "created_at" TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    )''',
)
MIGRATIONS = {1: (MIGRATION_NAMES[1], BASE_SCHEMA), 2: (MIGRATION_NAMES[2], CATALOG_SCHEMA), 3: (MIGRATION_NAMES[3], PERMISSION_SCHEMA), 4: (MIGRATION_NAMES[4], OWNERSHIP_SCHEMA), 5: (MIGRATION_NAMES[5], OPERATIONS_SCHEMA), 6: (MIGRATION_NAMES[6], RELEASED_ROUTES_SCHEMA), 7: (MIGRATION_NAMES[7], PUBLIC_INDEX_SCHEMA), 8: (MIGRATION_NAMES[8], SESSION_SCHEMA)}
HISTORY_SCHEMA = '''CREATE TABLE IF NOT EXISTS prettynb_schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    backup_path TEXT,
    backup_sha256 TEXT
)'''


def _backup(filename, version):
    """Delegate the consistent private snapshot while retaining history receipts."""
    database = Path(filename).expanduser().resolve()
    directory = database.parent / "migration-backups"
    if directory.is_symlink():
        raise RuntimeError("Migration backup directory must not be a symlink.")
    try:
        receipt = snapshot_sqlite(database, directory, prefix=f"{database.name}-from-v{version}")
    except SnapshotError:
        raise RuntimeError("Migration database backup failed; preserve state and retry from a verified checkpoint.") from None
    return str(receipt.path), receipt.sha256


async def _validate_base(connection):
    for table, required in BASE_COLUMNS.items():
        rows = await connection.fetch_all(f'PRAGMA table_info("{table}")')
        if not required <= {row["name"] for row in rows}:
            raise RuntimeError(f"Unsupported legacy {table} schema; preserve state and restore a supported backup.")


async def _apply_migration(connection, version):
    for statement in MIGRATIONS[version][1]:
        await connection.execute(statement)
    await _validate_base(connection)
    if version >= 2:
        await _validate_catalog(connection)
    if version >= 3:
        await _validate_permissions(connection)
    if version >= 4:
        await _validate_ownership(connection)
    if version >= 5:
        await _validate_operations(connection)
    if version >= 6:
        await _validate_released_routes(connection)
    if version >= 7:
        await _validate_public_index(connection)
    if version >= 8:
        await _validate_columns(connection, SESSION_COLUMNS, "publishing session")


async def _validate_catalog(connection):
    for table, required in CATALOG_COLUMNS.items():
        rows = await connection.fetch_all(f'PRAGMA table_info("{table}")')
        if not required <= {row["name"] for row in rows}:
            raise RuntimeError("Invalid publication catalog schema; restore a verified backup.")
    if await connection.fetch_all("PRAGMA foreign_key_check"):
        raise RuntimeError("Invalid publication catalog references; restore a verified backup.")


async def _validate_permissions(connection):
    for table, required in PERMISSION_COLUMNS.items():
        rows = await connection.fetch_all(f'PRAGMA table_info("{table}")')
        if not required <= {row["name"] for row in rows}:
            raise RuntimeError("Invalid permission schema; restore a verified backup.")


async def _validate_ownership(connection):
    rows = await connection.fetch_all("PRAGMA table_info(prettynb_notebooks)")
    if "owner_id" not in {row["name"] for row in rows}:
        raise RuntimeError("Invalid notebook ownership schema; restore a verified backup.")


async def _validate_operations(connection):
    rows = await connection.fetch_all("PRAGMA table_info(prettynb_operation_events)")
    if not {"id", "operation_id", "notebook_id", "user_id", "operation", "outcome", "status_code", "started_at", "finished_at"} <= {row["name"] for row in rows}:
        raise RuntimeError("Invalid operation log schema; restore a verified backup.")


async def _validate_released_routes(connection):
    rows = await connection.fetch_all("PRAGMA table_info(prettynb_released_routes)")
    if {row["name"] for row in rows} != {"route", "note_id"}:
        raise RuntimeError("Invalid released route schema; restore a verified backup.")


async def _validate_public_index(connection):
    await _validate_columns(connection, PUBLIC_INDEX_COLUMNS, "public index")
    if not await connection.fetch_all("SELECT 1 FROM prettynb_public_generation WHERE slot=1"):
        raise RuntimeError("Missing public catalog generation; restore a verified backup.")


async def _validate_columns(connection, tables, description):
    for table, required in tables.items():
        rows = await connection.fetch_all(f"PRAGMA table_info({table})")
        if required != {row["name"] for row in rows}:
            raise RuntimeError(f"Invalid {description} schema; restore a verified backup.")


async def migrate(connection, filename):
    """Upgrade before serving requests under the shared host-level writer lock."""
    tables = {row["name"] for row in await connection.fetch_all("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if any(name.startswith(("pnbp_", "pretty_notebook_")) for name in tables):
        raise RuntimeError("Legacy namespace database is unsupported; preserve it and configure fresh prettynb state.")
    if "prettynb_schema_migrations" in tables:
        columns = await connection.fetch_all("PRAGMA table_info(prettynb_schema_migrations)")
        if not {"version", "name", "applied_at", "backup_path", "backup_sha256"} <= {row["name"] for row in columns}:
            raise RuntimeError("Invalid migration history schema; preserve the database and restore a verified backup.")
        rows = await connection.fetch_all("SELECT version, name FROM prettynb_schema_migrations ORDER BY version")
        versions = [row["version"] for row in rows]
        if any(type(version) is not int or version < 1 or version > CURRENT_VERSION for version in versions):
            raise RuntimeError("Unsupported server schema version; use the matching application and backup.")
        if versions != list(range(1, len(versions) + 1)) or any(row["name"] != MIGRATIONS[row["version"]][0] for row in rows):
            raise RuntimeError("Inconsistent migration history; preserve the database and restore a verified backup.")
        version = len(versions)
    else:
        version = 0
    if version == CURRENT_VERSION:
        await _validate_base(connection)
        await _validate_catalog(connection)
        await _validate_permissions(connection)
        await _validate_ownership(connection)
        await _validate_operations(connection)
        await _validate_released_routes(connection)
        await _validate_public_index(connection)
        await _validate_columns(connection, SESSION_COLUMNS, "publishing session")
        return {"version": version, "backup_path": None, "backup_sha256": None}

    backup_path = backup_hash = None
    if filename != ":memory:" and tables - {"sqlite_sequence"}:
        backup_path, backup_hash = await asyncio.to_thread(_backup, filename, version)
    async with connection.transaction(rebuild=version < 4) as transaction:
        await transaction.execute(HISTORY_SCHEMA)
        for target in range(version + 1, CURRENT_VERSION + 1):
            await _apply_migration(transaction, target)
            await transaction.execute(
                "INSERT INTO prettynb_schema_migrations (version, name, applied_at, backup_path, backup_sha256) VALUES (?, ?, ?, ?, ?)",
                [target, MIGRATIONS[target][0], datetime.now(UTC).isoformat(), backup_path, backup_hash],
            )
    return {"version": CURRENT_VERSION, "backup_path": backup_path, "backup_sha256": backup_hash}
