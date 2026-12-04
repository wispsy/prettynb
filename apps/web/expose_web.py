"""Explicit native handlers over the application's shared services."""

from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field as dataclass_field
import logging
from typing import Annotated
from urllib.parse import urlsplit

from enforce_type import Length, Max, Min, compile_type
from backpack_store import AsyncSQLite, ConstraintError

from prettynb_web.api import catalog, layout_api, public_index, schema
from prettynb_web.api.database import use_database
from prettynb_web.web_errors import InputErrors
from prettynb_web.web_routing import MethodPolicy, WebApplication
from prettynb_web.web_hosts import TrustedHosts
from prettynb_web.web_reference import register as reference_routes

from expose_api import HTTPException, JSONResponse, Response

from prettynb_web.api.health import health_status
from prettynb_web.api.search_api import SearchField, results
from prettynb_web.native_requests import ApplicationRequest, json_value, query_input
from prettynb_web.native_publishing import PublishingAudit, register
from prettynb_web import native_routes


@dataclass(frozen=True, slots=True)
class SearchQuery:
    q: Annotated[str, Length(min=1, max=512)]
    field: SearchField = 'any'
    tag: list[str] = dataclass_field(default_factory=list)
    limit: Annotated[int, Min(1), Max(100)] = 20
    offset: Annotated[int, Min(0), Max(10_000)] = 0


SEARCH_QUERY = compile_type(SearchQuery, coerce=True)


class _SecurityHeaders:
    """Apply the existing security/no-store contract to native API responses."""

    def __init__(self, application, *, assets):
        self.application, self.assets = application, assets

    async def __call__(self, scope, receive, send):
        async def secured(event):
            if event['type'] == 'http.response.start':
                headers = list(event.get('headers', ()))
                existing = {name.lower() for name, _ in headers}
                selected = {
                    b'x-content-type-options': 'nosniff',
                    b'x-frame-options': 'DENY',
                    b'referrer-policy': 'strict-origin-when-cross-origin',
                    b'permissions-policy': 'camera=(), geolocation=(), microphone=()',
                    b'content-security-policy': self.assets.security_policy(),
                }
                path = scope['path'].removeprefix(scope.get('root_path', ''))
                if event['status'] in {200, 206, 304} and self.assets.cacheable(path):
                    selected[b'cache-control'] = 'public, max-age=31536000, immutable'
                if path.startswith('/api') or path == '/healthz':
                    selected[b'cache-control'] = 'no-store'
                headers.extend((name, value.encode('latin-1')) for name, value in selected.items()
                               if name not in existing)
                event = {**event, 'headers': headers}
            await send(event)
        await self.application(scope, receive, secured)


class ExposedApplication:
    """Application state and storage lifetime around explicit native HTTP routes."""

    framework = 'expose-api'

    def __init__(self, state, *, db_url, root_path, allowed_hosts):
        self.state, self.root_path = state, root_path
        self.authentication_overrides = {}
        self._lifespan_error = None

        @asynccontextmanager
        async def lifetime(app):
            self._lifespan_error = None
            try:
                async with AsyncExitStack() as stack:
                    location = urlsplit(db_url)
                    filename = location.netloc + location.path
                    if not filename or location.query or location.fragment:
                        raise RuntimeError('Select a SQLite database path without URL options.')
                    async with self.state.storage_lock:
                        database = await stack.enter_async_context(await AsyncSQLite.open(filename))
                        await database.execute('PRAGMA journal_size_limit=16384')
                        self.state.schema_migration = await schema.migrate(database, filename)
                    self.state.publications = catalog.PublicationStore(
                        self.state.pages_path, database, lock=self.state.storage_lock,
                    )
                    await self.state.publications.start()
                    self.state.public_index = public_index.PublicIndex(self.state.publications)
                    self.state.assets.validate_layout(await layout_api.get_layout_content())
                    self.state.database = database
                    stack.callback(delattr, self.state, 'database')
                    yield
            except BaseException as error:
                self._lifespan_error = error
                raise

        self.http_app = WebApplication(title='Pretty Notebook', max_body_size=16 * 1024 * 1024, lifespan=lifetime)
        self.http_app.add_middleware(_SecurityHeaders, assets=self.state.assets)
        self.http_app.add_middleware(PublishingAudit, services=self)
        self.http_app.add_middleware(TrustedHosts, allowed_hosts=allowed_hosts)
        self.http_app.add_middleware(MethodPolicy, routes=self.http_app.http_routes)
        reference_routes(self.http_app)

        @self.http_app.exception_handler(HTTPException)
        async def public_error(request, error):
            return JSONResponse({'detail': json_value(error.detail)}, status=error.status,
                                headers=error.headers or ())

        @self.http_app.exception_handler(InputErrors)
        async def input_error(request, error):
            return JSONResponse({'detail': json_value(error.details)}, status=422)

        @self.http_app.exception_handler(ConstraintError)
        async def invalid_record(request, error):
            return JSONResponse({'detail': [{'loc': [], 'msg': str(error), 'type': 'IntegrityError'}]}, status=422)

        @self.http_app.exception_handler(Exception)
        async def internal_error(request, error):
            status, message = getattr(error, 'status', None), getattr(error, 'message', None)
            if type(status) is int and 400 <= status < 500 and isinstance(message, str):
                return JSONResponse({'detail': message}, status=status, headers=getattr(error, 'headers', ()))
            logging.getLogger(__name__).error('Unhandled web application error (%s).', type(error).__name__)
            return Response(b'Internal Server Error', status=500, media_type='text/plain; charset=utf-8')

        @self.http_app.route('/healthz', public=True)
        async def health(request):
            return JSONResponse(await health_status())

        @self.http_app.route('/api/search', public=True)
        async def search(request):
            selected = query_input(request, SEARCH_QUERY)
            service_request = ApplicationRequest(request, self)
            value = await results(service_request, selected.q, selected.field,
                                  selected.tag, selected.limit, selected.offset)
            return JSONResponse(value)

        register(self.http_app, self, self.authentication_overrides)
        native_routes.register(self.http_app, self)

    async def __call__(self, scope, receive, send):
        root = (self.root_path or scope.get('root_path', '')).rstrip('/')
        selected_scope = {**scope, 'root_path': root}
        if scope['type'] == 'http' and hasattr(self.state, 'database'):
            with use_database(self.state.database):
                await self.http_app(selected_scope, receive, send)
        else:
            await self.http_app(selected_scope, receive, send)
        if scope['type'] == 'lifespan' and self._lifespan_error is not None:
            # Native public startup events are sanitized; local process owners
            # retain the original actionable storage/configuration diagnostic.
            raise self._lifespan_error
