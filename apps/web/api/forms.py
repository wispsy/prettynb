"""Local inbox for validated public form submissions."""

from datetime import UTC, datetime
import json

from .database import current_database


async def save_submission(form_name: str, payload: dict[str, str]) -> None:
    """Persist first; a future delivery service can run after this succeeds."""
    await current_database().execute(
        "INSERT INTO formsubmission (form_name, payload, created_at) VALUES (?, ?, ?)",
        [form_name, json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
         datetime.now(UTC).isoformat(sep=" ")],
    )


async def list_submissions(
    form_name: str,
    limit: int = 100,
    offset: int = 0,
):
    rows = await current_database().fetch_all(
        "SELECT id, form_name, payload, created_at FROM formsubmission "
        "WHERE form_name=? ORDER BY id DESC LIMIT ? OFFSET ?",
        [form_name, limit, offset],
    )
    for row in rows:
        row["payload"] = json.loads(row["payload"])
        timestamp = datetime.fromisoformat(row["created_at"])
        row["created_at"] = (timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=UTC)).astimezone(UTC)
    return rows
