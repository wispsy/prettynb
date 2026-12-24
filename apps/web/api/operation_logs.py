"""Notebook-scoped operation events with bounded retention and redacted fields."""

from expose_api import HTTPException
from prettynb_web.native_requests import ApplicationRequest as Request

from datetime import UTC, datetime, timedelta
import logging
from uuid import UUID, uuid4

from .database import current_database

from .auth_api import get_current_user
from .notebooks import notebook_record
from .permissions import authorize
from prettynb._internal.operation_logs import MAX_EVENTS, RETENTION_DAYS

OPERATIONS_SCHEMA = (
    '''CREATE TABLE prettynb_operation_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        operation_id TEXT NOT NULL,
        notebook_id TEXT NOT NULL REFERENCES prettynb_notebooks(id),
        user_id INTEGER REFERENCES user(id) ON DELETE SET NULL,
        operation TEXT NOT NULL CHECK(operation IN ('publish','image','prune')),
        outcome TEXT NOT NULL CHECK(outcome IN ('started','succeeded','failed')),
        status_code INTEGER,
        started_at TEXT NOT NULL,
        finished_at TEXT
    )''',
    'CREATE INDEX prettynb_operation_events_notebook_id ON prettynb_operation_events(notebook_id,id)',
)


async def _start(request, user, operation):
    slug = request.headers.get('X-PRETTYNB-Notebook', 'default')
    record = await notebook_record(slug)
    try:
        operation_id = str(UUID(request.headers.get('X-PRETTYNB-Operation-ID', '')))
    except ValueError:
        operation_id = str(uuid4())
    now = datetime.now(UTC)
    async with request.app.state.storage_lock:
        async with current_database().transaction() as connection:
            await connection.execute('DELETE FROM prettynb_operation_events WHERE notebook_id=? AND started_at<?', [record['id'], (now - timedelta(days=RETENTION_DAYS)).isoformat()])
            await connection.execute('DELETE FROM prettynb_operation_events WHERE id IN (SELECT id FROM prettynb_operation_events WHERE notebook_id=? ORDER BY id DESC LIMIT -1 OFFSET ?)', [record['id'], MAX_EVENTS - 1])
            rows = await connection.fetch_all('INSERT INTO prettynb_operation_events (operation_id,notebook_id,user_id,operation,outcome,started_at) VALUES (?,?,?,?,?,?) RETURNING id', [operation_id, record['id'], user.id, operation, 'started', now.isoformat()])
    return rows[0]['id'], operation_id


async def _finish(request, event_id, status_code):
    try:
        async with request.app.state.storage_lock:
            await current_database().execute('UPDATE prettynb_operation_events SET outcome=?,status_code=?,finished_at=? WHERE id=?', ['succeeded' if status_code < 400 else 'failed', status_code, datetime.now(UTC).isoformat(), event_id])
    except Exception:
        logging.getLogger(__name__).error('Could not finalize a server operation receipt.')


async def begin_audit(request):
    """Begin the same redacted operation receipt for either HTTP factory."""
    path = request.url.path.removeprefix(request.scope.get('root_path', ''))
    operation = None
    if request.method in {'POST', 'PUT'}:
        if (path in {'/api/publishment', '/api/publishing/publication', '/api/publishing/move'}
            or path.startswith('/api/publishing/sessions/') and path.endswith('/commit')):
            operation = 'publish'
        elif path in {'/api/image', '/api/publishing/image'}:
            operation = 'image'
    elif request.method == 'DELETE' and path.startswith(('/api/publishment/', '/api/publishing/publication/')):
        operation = 'prune'
    if operation is None:
        return None
    scheme, _, token = request.headers.get('Authorization', '').partition(' ')
    if scheme.casefold() != 'bearer' or not token:
        return None
    try:
        user = await get_current_user(token)
        await authorize(user, 'publish', request.headers.get('X-PRETTYNB-Notebook', 'default'))
        await notebook_record(request.headers.get('X-PRETTYNB-Notebook', 'default'))
    except HTTPException:
        return None
    try:
        return await _start(request, user, operation)
    except Exception:
        raise HTTPException(503, 'Operation logging is unavailable; no publication was attempted.') from None


async def list_logs(request: Request, limit: int = 100, before: int = 0, user=None):
    record = await notebook_record(request.headers.get('X-PRETTYNB-Notebook', 'default'))
    return await current_database().fetch_all('SELECT id,operation_id,user_id,operation,outcome,status_code,started_at,finished_at FROM prettynb_operation_events WHERE notebook_id=? AND (?=0 OR id<?) ORDER BY id DESC LIMIT ?', [record['id'], before, before, limit])
