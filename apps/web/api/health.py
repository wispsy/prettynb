"""Shared readiness service for the explicitly selected HTTP factories."""

from expose_api import HTTPException

from .database import current_database

from . import layout_api


async def health_status():
    try:
        await current_database().execute('SELECT 1')
        await layout_api.get_layout_content()
    except Exception as error:
        raise HTTPException(503, 'Persistent storage is unavailable.') from error
    return {'status': 'ok'}
