"""Explicit native bindings for accounts, site administration and public pages."""

from dataclasses import asdict, dataclass, field as dataclass_field
from typing import Annotated, Literal

from enforce_type import Length, Max, Min, compile_type

from expose_api import JSONResponse, Response
from expose_api import HTTPException
from pydantic import TypeAdapter

from prettynb_web.api import auth_api, forms as inbox, layout_api, notebooks, operation_logs, permissions, site_api
from prettynb_web.api.search_api import SearchField
from prettynb_web.native_requests import (ApplicationRequest, Authentication, JSONBody, ResponseMetadata, UploadBody,
    file_input, form_input, model_input, query_input, raise_inputs, response_for, validated)
from prettynb_web.native_assets import register as register_assets, StaticResponse
from prettynb_web.views import forms, home, navigation, search


@dataclass(frozen=True, slots=True)
class TokenForm:
    username: str
    password: str
    grant_type: Literal['password'] | None = None
    scope: str = ''
    client_id: str | None = None
    client_secret: str | None = None


@dataclass(frozen=True, slots=True)
class ThemeForm:
    darkmode: Literal['darkmode', 'lightmode']
    return_to: str = '/'


@dataclass(frozen=True, slots=True)
class AppearanceForm:
    font: Literal['sans', 'serif', 'mono']
    mode: Literal['light', 'dark', 'system'] | None = None
    theme: Literal['forest', 'paper', 'dark', 'midnight'] | None = None
    density: Literal['comfortable', 'compact'] | None = None
    accent: str | None = None
    radius: int | None = None
    return_to: str = '/'


@dataclass(frozen=True, slots=True)
class InboxQuery:
    limit: Annotated[int, Min(1), Max(100)] = 100
    offset: Annotated[int, Min(0)] = 0


@dataclass(frozen=True, slots=True)
class LogQuery:
    limit: Annotated[int, Min(1), Max(100)] = 100
    before: Annotated[int, Min(0)] = 0


@dataclass(frozen=True, slots=True)
class NavigationQuery:
    directory: Annotated[str, Length(max=499)] = ''
    limit: Annotated[int, Min(1), Max(100)] = 50
    offset: Annotated[int, Min(0), Max(10_000)] = 0


@dataclass(frozen=True, slots=True)
class PageSearchQuery:
    q: Annotated[str, Length(max=512)] = ''
    field: SearchField = 'any'
    tag: list[str] = dataclass_field(default_factory=list)
    limit: Annotated[int, Min(1), Max(100)] = 20
    offset: Annotated[int, Min(0), Max(10_000)] = 0


@dataclass(frozen=True, slots=True)
class ContentQuery:
    related: bool = True


INBOX_QUERY = compile_type(InboxQuery, coerce=True)
LOG_QUERY = compile_type(LogQuery, coerce=True)
NAVIGATION_QUERY = compile_type(NavigationQuery, coerce=True)
PAGE_SEARCH_QUERY = compile_type(PageSearchQuery, coerce=True)
CONTENT_QUERY = compile_type(ContentQuery, coerce=True)
TOKEN_FORM = compile_type(TokenForm)
THEME_FORM = compile_type(ThemeForm)
APPEARANCE_FORM = compile_type(AppearanceForm, coerce=True)


def register(app, services):
    adapters = {schema: TypeAdapter(schema) for schema in (auth_api.UserInput, auth_api.PasswordInput,
        permissions.RoleInput, permissions.GrantInput, permissions.CredentialInput,
        notebooks.NotebookInput, layout_api.PRETTYNBWebLayout)}
    integer = TypeAdapter(int)

    def context(request):
        return ApplicationRequest(request, services)

    async def user(request):
        return (await request.resolve(Authentication)).user

    def access(permission=None, wire=None):
        async def allowed(request):
            if wire is not None:
                await request.resolve(wire)
            identity = await user(request)
            if permission is not None:
                await permissions.authorize(identity, permission, context(request).headers.get('X-PRETTYNB-Notebook', 'default'))
            return True
        return allowed

    async def path_body(request, name, schema):
        errors = []
        identifier = validated(integer, request.path_params[name], ('path', name), errors)
        value = validated(adapters[schema], (await request.resolve(JSONBody)).value, ('body',), errors)
        raise_inputs(errors)
        return identifier, value

    @app.route('/api/users', methods=('POST',), public=True)
    async def create_user(request):
        await request.resolve(JSONBody)
        scheme, _, token = context(request).headers.get('Authorization', '').partition(' ')
        identity = await auth_api.get_optional_user(token if scheme.casefold() == 'bearer' else None)
        data = await model_input(request, adapters[auth_api.UserInput])
        return response_for(await auth_api.create_user(data, context(request), identity))

    @app.route('/api/token', methods=('POST',), public=True)
    async def token(request):
        data = await form_input(request, TOKEN_FORM)
        metadata = ResponseMetadata(headers={})
        result = await auth_api.generate_token(metadata, data)
        return JSONResponse(result, headers=metadata.headers)

    @app.route('/api/users/me', authorize=access())
    async def current(request):
        return response_for(await auth_api.get_user(await user(request)))

    @app.route('/api/users/me', methods=('POST',), authorize=access(wire=JSONBody))
    async def password(request):
        return response_for(await auth_api.reset_password(await model_input(request, adapters[auth_api.PasswordInput]), await user(request)))

    @app.route('/api', authorize=access())
    async def index(request):
        return response_for(await auth_api.api_index(await user(request)))

    @app.route('/api/users/{user_id}/role', methods=('PUT',), authorize=access('admin', JSONBody))
    async def role(request):
        identifier, value = await path_body(request, 'user_id', permissions.RoleInput)
        return response_for(await permissions.set_role(identifier, value, context(request)))

    @app.route('/api/users/{user_id}/grants', methods=('PUT',), authorize=access('admin', JSONBody))
    async def grants(request):
        identifier, value = await path_body(request, 'user_id', permissions.GrantInput)
        return response_for(await permissions.set_grants(identifier, value, context(request)))

    @app.route('/api/credentials', methods=('POST',), authorize=access('account', JSONBody))
    async def create_credential(request):
        data = await model_input(request, adapters[permissions.CredentialInput])
        return response_for(await permissions.create_credential(data, await user(request)), status=201)

    @app.route('/api/credentials', authorize=access('account'))
    async def credentials(request):
        return response_for(await permissions.list_credentials(await user(request)))

    @app.route('/api/credentials/{credential_id}', methods=('DELETE',), authorize=access('account'))
    async def revoke(request):
        errors = []
        identifier = validated(integer, request.path_params['credential_id'], ('path', 'credential_id'), errors)
        raise_inputs(errors)
        await permissions.revoke_credential(identifier, await user(request))
        return Response(status=204)

    @app.route('/api/notebooks', methods=('POST',), authorize=access('admin', JSONBody))
    async def create_notebook(request):
        data = await model_input(request, adapters[notebooks.NotebookInput])
        return response_for(await notebooks.create_notebook(data, context(request)), status=201)

    @app.route('/api/notebooks', authorize=access('account'))
    async def list_notebooks(request):
        return response_for(await notebooks.list_notebooks(await user(request)))

    @app.route('/api/forms/{form_name}/submissions', authorize=access('inbox'))
    async def submissions(request):
        query = query_input(request, INBOX_QUERY)
        return response_for(await inbox.list_submissions(request.path_params['form_name'], query.limit, query.offset))

    @app.route('/api/logs', authorize=access('logs'))
    async def logs(request):
        query = query_input(request, LOG_QUERY)
        return response_for(await operation_logs.list_logs(context(request), query.limit, query.before, await user(request)))

    @app.route('/api/layout', methods=('POST',), authorize=access('site', JSONBody))
    async def layout(request):
        data = await model_input(request, adapters[layout_api.PRETTYNBWebLayout])
        return response_for(await layout_api.layout_post(data, context(request)), status=201)

    @app.route('/api/appearance/stylesheet', methods=('PUT',), authorize=access('site'))
    async def css_upload(request):
        return response_for(await site_api.stylesheet_put(context(request)))

    @app.route('/api/favicon', methods=('POST',), authorize=access('site', UploadBody))
    async def favicon_upload(request):
        return response_for(await site_api.favicon_post(context(request), await file_input(request)), status=201)

    @app.route('/static/custom/appearance.css', public=True)
    async def css(request):
        return response_for(await site_api.stylesheet_get(context(request)))

    @app.route('/static/favicon/{asset}', public=True)
    async def favicon_asset(request):
        asset = request.path_params['asset']
        if asset.endswith('.png'):
            return response_for(await site_api.favicon_get(context(request), asset[:-4]))
        from expose_api import StaticFiles
        return StaticResponse(StaticFiles(services.state.assets.root), '/static')

    register_assets(app, services)

    @app.route('/api/', methods=('GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'), public=True)
    @app.route('/api/{unknown:path}', methods=('GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS'), public=True)
    async def unknown_api(request):
        raise HTTPException(404, 'Not Found')

    @app.route('/forms/{form_name}', methods=('POST',), public=True)
    async def submit(request):
        return response_for(await forms.submit_form(context(request), request.path_params['form_name']))

    @app.route('/n/search', public=True)
    async def search_page(request):
        query = query_input(request, PAGE_SEARCH_QUERY)
        return response_for(await search.search(
            context(request), q=query.q, field=query.field, tag=query.tag, limit=query.limit, offset=query.offset))

    @app.route('/n', public=True)
    async def navigation_page(request):
        query = query_input(request, NAVIGATION_QUERY)
        return response_for(await navigation.notebook_index(
            context(request), directory=query.directory, limit=query.limit, offset=query.offset))

    @app.route('/contact', public=True)
    async def contact(request):
        return response_for(await home.contact(context(request)))

    @app.route('/', public=True)
    async def homepage(request):
        return response_for(await home.home(context(request)))

    @app.route('/theme', methods=('POST',), public=True)
    async def theme(request):
        data = await form_input(request, THEME_FORM)
        return response_for(await home.set_theme(context(request), **asdict(data)))

    @app.route('/appearance', methods=('POST',), public=True)
    async def appearance(request):
        data = await form_input(request, APPEARANCE_FORM)
        return response_for(await home.set_appearance(context(request), **asdict(data)))

    @app.route('/appearance', public=True)
    async def preferences(request):
        return response_for(await home.appearance_preferences(context(request)))

    @app.route('/favicon.ico', public=True)
    async def favicon(request):
        return response_for(await home.favicon(context(request)))

    @app.route('/{content:path}', public=True)
    async def content(request):
        query = query_input(request, CONTENT_QUERY)
        return response_for(await home.content(context(request), request.path_params['content'], query.related))
