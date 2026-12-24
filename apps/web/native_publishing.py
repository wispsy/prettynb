"""Explicit authenticated publishing routes and operation receipt middleware."""

from typing import Annotated

from expose_api import HTTPRequest, JSONResponse
from expose_api import HTTPException
from enforce_type import Length, Limits, compile_type

from prettynb_web.api import operation_logs, permissions, publish_api, publishing_api, publishing_sessions
from prettynb_web.api.notebooks import image_directory
from prettynb_web.native_requests import (ApplicationRequest, Authentication, BODY_LIMIT, JSONBody,
    UploadBody, authentication, file_input, json_body, model_input, response_for, upload_body)

class PublishingAudit:
    def __init__(self, application, *, services):
        self.application, self.services = application, services

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.application(scope, receive, send)
            return
        request = ApplicationRequest(HTTPRequest(scope, receive, max_body_size=BODY_LIMIT), self.services)
        try:
            receipt = await operation_logs.begin_audit(request)
        except HTTPException as error:
            await JSONResponse({'detail': error.detail}, status=error.status)(scope, receive, send)
            return
        if receipt is None:
            await self.application(scope, receive, send)
            return
        event_id, operation_id = receipt
        finished = False
        async def audited(event):
            nonlocal finished
            if event['type'] == 'http.response.start':
                await operation_logs._finish(request, event_id, event['status'])
                finished = True
                event = {**event, 'headers': [*event.get('headers', ()),
                         (b'x-prettynb-operation-id', operation_id.encode('ascii'))]}
            await send(event)
        try:
            await self.application(scope, receive, audited)
        finally:
            if not finished:
                await operation_logs._finish(request, event_id, 500)


def register(app, services, overrides):
    publication = compile_type(publish_api.PublicationInput)
    claims = compile_type(Annotated[list[publish_api.RouteClaim], Length(max=200)])
    checked = compile_type(publishing_api.CheckedPublication)
    move_input = compile_type(publishing_api.MovePublication)
    manifest = compile_type(publishing_sessions.Manifest, limits=Limits(max_items=publishing_sessions.MAX_ITEMS))
    page_upload = compile_type(publishing_sessions.PageUpload)
    async def load_authentication(request):
        return await authentication(request, overrides)
    app.provide(Authentication, load_authentication)
    app.provide(JSONBody, json_body)
    app.provide(UploadBody, upload_body)

    def access(wire=None):
        async def authorized(request):
            # Preserve wire-syntax-before-auth and semantic-validation-after-auth
            # ordering. Managed uploads stay owned through response completion.
            if wire is not None:
                await request.resolve(wire)
            user = (await request.resolve(Authentication)).user
            await permissions.authorize(user, 'publish',
                ApplicationRequest(request, services).headers.get('X-PRETTYNB-Notebook', 'default'))
            return True
        return authorized

    def context(request):
        return ApplicationRequest(request, services)

    @app.route('/api/publishment', methods=('POST',), authorize=access(JSONBody))
    async def publish_legacy(request):
        data = await model_input(request, publication)
        return response_for(await publish_api.publishment_post(data, context(request)), status=201)

    @app.route('/api/routes/preview', methods=('POST',), authorize=access(JSONBody))
    async def preview(request):
        data = await model_input(request, claims)
        return response_for(await publish_api.routes_preview(context(request), data))

    @app.route('/api/image', methods=('POST',), authorize=access(UploadBody))
    async def image_legacy(request):
        return response_for(await publish_api.image_post(context(request), await file_input(request)), status=201)

    @app.route('/api/publishments', authorize=access())
    async def inventory_legacy(request):
        return response_for(await publish_api.publishments_get(context(request)))

    @app.route('/api/images', authorize=access())
    async def images_legacy(request):
        return response_for(await publish_api.images_get(context(request)))

    @app.route('/api/publishment/', methods=('DELETE',), authorize=access())
    @app.route('/api/publishment/{pub_name:path}', methods=('DELETE',), authorize=access())
    async def delete_legacy(request):
        return response_for(await publish_api.publishment_delete(request.path_params.get('pub_name', ''), context(request)))

    @app.route('/api/publishing/capabilities', authorize=access())
    async def capabilities(request):
        return response_for(await publishing_api.capabilities())

    @app.route('/api/publishing/inventory', authorize=access())
    async def inventory(request):
        return response_for(await publishing_api.inventory(context(request)))

    @app.route('/api/publishing/catalog', authorize=access())
    async def catalog_inventory(request):
        return response_for(await publishing_api.catalog_inventory(context(request)))

    @app.route('/api/publishing/move', methods=('POST',), authorize=access(JSONBody))
    async def move(request):
        data = await model_input(request, move_input)
        return response_for(await publishing_api.move(context(request), data))

    @app.route('/api/publishing/publication', methods=('PUT',), authorize=access(JSONBody))
    async def publish(request):
        data = await model_input(request, checked)
        return response_for(await publishing_api.publish(context(request), data))

    @app.route('/api/publishing/publication/', methods=('DELETE',), authorize=access())
    @app.route('/api/publishing/publication/{name:path}', methods=('DELETE',), authorize=access())
    async def delete(request):
        release = request.query_params.get('release_route')
        if release not in (None, 'true'):
            raise HTTPException(400, 'Use release_route=true to release the publication URLs.')
        return response_for(await publishing_api.delete(
            context(request), request.path_params.get('name', ''), release_route=release == 'true'))

    @app.route('/api/publishing/image', methods=('PUT',), authorize=access(UploadBody))
    async def image(request):
        return response_for(await publishing_api.image(context(request), await file_input(request)))

    async def owner(request):
        return (await request.resolve(Authentication)).user.id

    def session_id(request):
        return request.path_params['session']

    def position(request):
        selected = request.path_params['position']
        if not selected.isascii() or not selected.isdecimal() or len(selected) > 4:
            raise HTTPException(404, 'No such manifest entry.')
        return int(selected)

    @app.route('/api/publishing/sessions', methods=('POST',), authorize=access(JSONBody))
    async def begin(request):
        data = await model_input(request, manifest)
        return response_for(await publishing_sessions.begin(context(request), await owner(request), data))

    @app.route('/api/publishing/sessions/{session}', authorize=access())
    async def status(request):
        return response_for(await publishing_sessions.status(context(request), await owner(request), session_id(request)))

    @app.route('/api/publishing/sessions/{session}', methods=('DELETE',), authorize=access())
    async def abort(request):
        return response_for(await publishing_sessions.abort(context(request), await owner(request), session_id(request)))

    @app.route('/api/publishing/sessions/{session}/commit', methods=('POST',), authorize=access())
    async def commit(request):
        return response_for(await publishing_sessions.commit(context(request), await owner(request), session_id(request)))

    @app.route('/api/publishing/sessions/{session}/pages/{position}', methods=('PUT',), authorize=access(JSONBody))
    async def stage_page(request):
        data = await model_input(request, page_upload)
        return response_for(await publishing_sessions.stage(
            context(request), await owner(request), session_id(request), position(request), 'page', data.content))

    @app.route('/api/publishing/sessions/{session}/images/{position}', methods=('PUT',), authorize=access(UploadBody))
    async def stage_image(request):
        file = await file_input(request)
        _, content = await publish_api.read_image_upload(file, directory=await image_directory(context(request)))
        return response_for(await publishing_sessions.stage(
            context(request), await owner(request), session_id(request), position(request), 'image', content,
            filename=file.filename))
