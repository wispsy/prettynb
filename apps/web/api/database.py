"""Bind SQL services to the connection selected by the current application."""

from contextlib import contextmanager
from contextvars import ContextVar

from backpack_store import AsyncSQLite


_current_database: ContextVar[AsyncSQLite] = ContextVar("web_database")


def current_database() -> AsyncSQLite:
    return _current_database.get()


@contextmanager
def use_database(database: AsyncSQLite):
    token = _current_database.set(database)
    try:
        yield
    finally:
        _current_database.reset(token)
