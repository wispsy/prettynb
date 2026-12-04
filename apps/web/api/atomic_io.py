"""Atomic replacement for the web app's small text files."""

import asyncio
from os import fchmod, fdopen, replace, fsync, link
from pathlib import Path
from stat import S_IMODE
from tempfile import mkstemp


def create_text_once(target: Path, content: str) -> bool:
    """Publish complete private defaults atomically; an existing target wins."""
    descriptor, name = mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=target.parent)
    temporary = Path(name)
    try:
        with fdopen(descriptor, "w", encoding="utf-8") as pending:
            pending.write(content)
            pending.flush()
            fsync(pending.fileno())
        try:
            link(temporary, target)
        except FileExistsError:
            return False
        return True
    finally:
        temporary.unlink(missing_ok=True)


def _write_pending(descriptor: int, content: bytes, mode: int | None) -> None:
    with fdopen(descriptor, "wb") as pending:
        if mode is not None:
            fchmod(pending.fileno(), mode)
        pending.write(content)
        pending.flush()
        fsync(pending.fileno())


async def atomic_write_text(target: Path, content: str) -> None:
    """Publish complete UTF-8 text with one filesystem replacement."""
    await atomic_write_bytes(target, content.encode("utf-8"))


async def atomic_write_bytes(target: Path, content: bytes) -> None:
    """Atomically replace a file while preserving its mode."""
    try:
        existing_mode = S_IMODE(target.stat().st_mode)
    except FileNotFoundError:
        existing_mode = None

    descriptor, name = mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=target.parent
    )
    temporary = Path(name)
    write = asyncio.create_task(asyncio.to_thread(_write_pending, descriptor, content, existing_mode))
    try:
        await asyncio.shield(write)
        replace(temporary, target)
    finally:
        # A cancelled request skips replacement, even if its thread finishes the write.
        try:
            if not write.done():
                await asyncio.gather(write, return_exceptions=True)
        finally:
            temporary.unlink(missing_ok=True)
