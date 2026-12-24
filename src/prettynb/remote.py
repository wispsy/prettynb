"""Read-only remote views and explicit, revision-checked lifecycle plans."""

from dataclasses import asdict, dataclass, replace
from pathlib import Path

from ._internal import discovery, http, publication_plan as plans, publication_state as state, routes
from ._internal.operation_logs import operation


def _name(value):
    if not isinstance(value, str):
        raise ValueError('A publication name must be text.')
    value = value.removeprefix('/').removesuffix('.html')
    routes.validate_route('/' + value, allow_namespace=True)
    return value + '.html'


def _page(records, limit, offset):
    if type(limit) is not int or not 1 <= limit <= 200 or type(offset) is not int or offset < 0:
        raise ValueError('Remote reports require limit 1–200 and a nonnegative offset.')
    return {'pages': records[offset:offset + limit], 'page_count': len(records),
            'limit': limit, 'offset': offset, 'truncated': len(records) > offset + limit}


def _catalog(notebook, *, moving=False, releasing=False):
    capabilities = plans.negotiate(notebook, 'checked')
    if releasing and capabilities.get('checked_route_release') is not True:
        raise ValueError('The server lacks checked route release; update the deployed server.')
    if capabilities.get('catalog_states') is not True or (moving and capabilities.get('checked_moves') is not True):
        raise ValueError('The server lacks checked catalog recovery; update the deployed server before moving or listing deleted publications.')
    data = notebook._api_request(http.get, '/api/publishing/catalog', headers=notebook.get_headers()).json()
    if not isinstance(data, dict) or not plans._uuid(data.get('notebook_id')):
        raise ValueError('Invalid remote catalog notebook identity.')
    records = data.get('pages')
    if not isinstance(records, list) or len(records) > plans.MAX_RECORDS:
        raise ValueError('Invalid or oversized remote catalog.')
    result, identities = {}, set()
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get('pub_name'), str):
            raise ValueError('Invalid remote catalog record.')
        name = record['pub_name']
        if _name(name) != name or name in result or not plans._uuid(record.get('id')) or record['id'] in identities:
            raise ValueError('Invalid or duplicate remote catalog identity/name.')
        if (record.get('notebook_id') != data['notebook_id'] or record.get('state') not in {'public', 'deleted'}
            or type(record.get('revision')) is not int or record['revision'] < 1
            or not isinstance(record.get('state_etag'), str) or not plans.ETAG.fullmatch(record['state_etag'])
            or not isinstance(record.get('rendered_hash'), str) or not plans.DIGEST.fullmatch(record['rendered_hash'])
            or not isinstance(record.get('aliases'), list)):
            raise ValueError('Invalid remote catalog state or revision.')
        if record['state'] == 'public' and (not isinstance(record.get('etag'), str) or not plans.ETAG.fullmatch(record['etag'])):
            raise ValueError('A public catalog record requires its publication ETag.')
        if record['state'] == 'deleted' and record.get('etag') is not None:
            raise ValueError('A deleted catalog record cannot advertise a public ETag.')
        for alias in record['aliases']:
            routes.validate_route(alias, allow_namespace=True)
        identities.add(record['id'])
        result[name] = record
    return data['notebook_id'], result


@dataclass(frozen=True)
class RemoteAction:
    name: str
    action: str
    expected_etag: str
    previous_name: str | None = None
    identity: str | None = None
    revision: int | None = None
    state: str = 'public'
    restore: bool = False
    released_routes: tuple[str, ...] = ()


@dataclass(frozen=True)
class RemotePlan:
    root: str
    target: str
    notebook_id: str | None
    server_notebook_id: str
    kind: str
    pages: tuple[RemoteAction, ...]
    sources: tuple
    identity_hash: str | None
    checkpoint_hash: str | None
    fingerprint: str
    directory: str | None = None
    discovery: tuple = ()

    def preview(self, *, limit=200, offset=0):
        return {'dry_run': True, 'operation': self.kind, 'target': self.target,
                'notebook_id': self.notebook_id, 'server_notebook_id': self.server_notebook_id,
                **_page([asdict(page) for page in self.pages], limit, offset)}


class RemoteNotebook:
    """Lifecycle operations for one explicitly selected notebook and server."""

    def __init__(self, notebook):
        self.notebook = notebook

    def list(self, *, include_deleted=False, limit=200, offset=0):
        _page([], limit, offset)
        if type(include_deleted) is not bool:
            raise ValueError('include_deleted must be boolean.')
        if include_deleted:
            server_id, records = _catalog(self.notebook)
        else:
            plans.negotiate(self.notebook, 'checked')
            server_id, records, _ = plans.read_inventory(self.notebook)
        return {'dry_run': True, 'server_notebook_id': server_id,
                **_page([dict(record) for _, record in sorted(records.items())], limit, offset)}

    def diff(self, **kwargs):
        return self.notebook.publication_plan(mode='checked', **kwargs)

    def _plan(self, kind, server_id, actions, *, directory=None):
        nb = self.notebook
        sources, identity_hash = plans.refresh_sources(nb)
        checkpoint, checkpoint_hash = state.read(nb.NOTE_PATH)
        plan = RemotePlan(str(Path(nb.NOTE_PATH).resolve()), plans.api_target(nb), nb.notebook_id,
            server_id, kind, tuple(actions), sources, identity_hash, checkpoint_hash,
            plans.renderer_fingerprint(nb), directory, discovery.policy(nb))
        state.binding(checkpoint, plan)
        return plan

    def plan_move(self, previous_name, name, *, restore=False, expected_identity=None):
        if type(restore) is not bool:
            raise ValueError('restore must be boolean.')
        previous_name, name = _name(previous_name), _name(name)
        if previous_name == name and not restore:
            raise ValueError('Choose a different destination, or explicitly restore the retained page.')
        server_id, catalog = _catalog(self.notebook, moving=True)
        source = catalog.get(previous_name)
        if source is None:
            raise ValueError('The previous canonical publication is absent from the selected catalog.')
        if expected_identity is not None and source['id'] != expected_identity:
            raise ValueError('The previous canonical route no longer belongs to the reviewed publication identity.')
        claim = {'name': name[:-5], 'previous_name': previous_name[:-5]}
        preview = self.notebook._api_request(http.post, '/api/routes/preview',
            json=[claim], headers=self.notebook.get_headers()).json()
        if not isinstance(preview, dict) or preview.get('valid') is not True:
            conflicts = preview.get('conflicts') if isinstance(preview, dict) else None
            detail = '; '.join(item.get('detail', '') for item in conflicts if isinstance(item, dict) and isinstance(item.get('detail'), str)) if isinstance(conflicts, list) else 'Invalid route preview.'
            raise ValueError(plans.diagnostic(self.notebook, detail) or 'Remote route move conflicts.')
        action = RemoteAction(name, 'move', source['state_etag'], previous_name,
            source['id'], source['revision'], source['state'], restore)
        return self._plan('move', server_id, [action])

    def plan_delete(self, name, *, release_route=False):
        if type(release_route) is not bool:
            raise ValueError('release_route must be boolean.')
        name = _name(name)
        if release_route:
            server_id, catalog = _catalog(self.notebook, releasing=True)
            source = catalog.get(name)
            if source is None:
                raise ValueError('Route release requires an existing canonical publication.')
            action = RemoteAction(name, 'release', source['state_etag'], identity=source['id'],
                revision=source['revision'], state=source['state'],
                released_routes=('/' + name[:-5], *source['aliases']))
            return self._plan('release', server_id, [action])
        plans.negotiate(self.notebook, 'checked')
        server_id, pages, _ = plans.read_inventory(self.notebook)
        source = pages.get(name)
        if source is None or source.get('etag') is None:
            raise ValueError('Delete requires an existing canonical publication with a checked ETag.')
        return self._plan('delete', server_id, [RemoteAction(name, 'delete', source['etag'])])

    def plan_prune(self, *, directory=None):
        nb = self.notebook
        nb._require_clean_notes('plan remote pruning')
        directory = discovery.publication_directory(nb, directory, True)
        plans.refresh_sources(nb)
        claimed = routes.claimed_publications(nb.publication_routes()['routes'])
        plans.negotiate(nb, 'checked')
        server_id, remote, _ = plans.read_inventory(nb)
        checkpoint, _ = state.read(nb.NOTE_PATH)
        receipts = checkpoint['targets'].get(plans.api_target(nb), {}).get('pages', {})
        actions = []
        for name, page in sorted(remote.items()):
            if name not in claimed and discovery.may_prune(nb, directory, receipts, name):
                if page.get('etag') is None:
                    raise ValueError('Legacy publications need catalog import before checked pruning.')
                actions.append(RemoteAction(name, 'delete', page['etag']))
        return self._plan('prune', server_id, actions, directory=directory)

    def _validate(self, plan):
        nb = self.notebook
        if not isinstance(plan, RemotePlan) or plan.kind not in {'move', 'delete', 'prune', 'release'}:
            raise ValueError('Expected a checked remote lifecycle plan.')
        try:
            snapshot = plans.source_snapshot(nb)
        except (ValueError, FileNotFoundError) as error:
            raise ValueError('Remote plan no longer matches the local notebook sources; review a fresh plan.') from error
        if (str(Path(nb.NOTE_PATH).resolve()) != plan.root or plans.api_target(nb) != plan.target
            or nb.notebook_id != plan.notebook_id or plans.renderer_fingerprint(nb) != plan.fingerprint
            or discovery.policy(nb) != plan.discovery
            or snapshot != (plan.sources, plan.identity_hash)):
            raise ValueError('Remote plan no longer matches the local notebook, target or settings.')
        checkpoint, checkpoint_hash = state.read(nb.NOTE_PATH)
        state.binding(checkpoint, plan)
        if checkpoint_hash != plan.checkpoint_hash:
            raise ValueError('Sync receipts changed; review a fresh remote plan.')
        if plan.kind != 'prune' and len(plan.pages) != 1:
            raise ValueError('This lifecycle plan requires exactly one publication.')
        if plan.kind == 'move':
            server_id, current = _catalog(nb, moving=True)
        elif plan.kind == 'release':
            server_id, current = _catalog(nb, releasing=True)
        else:
            plans.negotiate(nb, 'checked')
            server_id, current, _ = plans.read_inventory(nb)
        if server_id != plan.server_notebook_id:
            raise ValueError('Remote plan belongs to a different server notebook.')
        claimed = routes.claimed_publications(nb.publication_routes()['routes']) if plan.kind == 'prune' else set()
        saved = state.binding(checkpoint, plan)
        if plan.kind == 'prune':
            nb._require_clean_notes('execute remote pruning')
            discovery.publication_directory(nb, plan.directory, True)
        seen = set()
        for action in plan.pages:
            if _name(action.name) != action.name or action.name in seen or not isinstance(action.expected_etag, str) or not plans.ETAG.fullmatch(action.expected_etag):
                raise ValueError('Invalid remote action name or revision token.')
            seen.add(action.name)
            if plan.kind == 'move':
                source = current.get(action.previous_name)
                if (action.action != 'move' or not source or source['id'] != action.identity
                    or source['revision'] != action.revision or source['state'] != action.state
                    or source['state_etag'] != action.expected_etag or type(action.restore) is not bool):
                    raise ValueError('Remote publication state changed; review a fresh move plan.')
            elif plan.kind == 'release':
                source = current.get(action.name)
                if (action.action != 'release' or not source or source['id'] != action.identity
                    or source['revision'] != action.revision or source['state'] != action.state
                    or source['state_etag'] != action.expected_etag
                    or action.released_routes != ('/' + action.name[:-5], *source['aliases'])):
                    raise ValueError('Remote publication state changed; review a fresh route release plan.')
            else:
                source = current.get(action.name)
                if action.action != 'delete' or source is None or source.get('etag') != action.expected_etag:
                    raise ValueError('Remote publication changed; review a fresh delete plan.')
                if plan.kind == 'prune' and (action.name in claimed or not discovery.may_prune(nb, plan.directory, saved['pages'] if saved else {}, action.name)):
                    raise ValueError('Remote prune cannot delete a currently claimed or unrelated publication.')

    def execute(self, plan):
        self._validate(plan)
        nb = self.notebook
        result = {'dry_run': False, 'operation': plan.kind, 'pages': []}
        with operation(plan.root, 'publish' if plan.kind == 'move' else 'prune'):
            for action in plan.pages:
                if plan.kind == 'move':
                    response = nb._api_request(http.post, '/api/publishing/move',
                        headers={**nb.get_headers(), 'If-Match': action.expected_etag},
                        json={'name': action.name[:-5], 'previous_name': action.previous_name[:-5], 'restore': action.restore})
                    receipt = response.json()
                    if (not isinstance(receipt, dict) or receipt.get('id') != action.identity
                        or receipt.get('name') != action.name[:-5] or receipt.get('previous_name') != action.previous_name[:-5]
                        or receipt.get('revision') != action.revision + 1
                        or receipt.get('state') != ('public' if action.restore else action.state)
                        or not isinstance(receipt.get('state_etag'), str) or not plans.ETAG.fullmatch(receipt['state_etag'])
                        or response.headers.get('ETag') != receipt['state_etag']):
                        raise ValueError('Invalid move receipt; refresh the catalog before retrying.')
                    state.record(plan, 'delete', replace(action, name=action.previous_name))
                else:
                    path = '/api/publishing/publication/' + action.name[:-5]
                    if plan.kind == 'release':
                        path += '?release_route=true'
                    response = nb._api_request(http.delete, path,
                        headers={**nb.get_headers(), 'If-Match': action.expected_etag})
                    receipt = response.json()
                    if not isinstance(receipt, dict) or receipt.get('name') != action.name[:-5] or receipt.get('deleted') is not True:
                        raise ValueError('Invalid delete receipt; refresh the inventory before retrying.')
                    if plan.kind == 'release' and (receipt.get('id') != action.identity
                        or receipt.get('revision') != action.revision
                        or receipt.get('released_routes') != list(action.released_routes)):
                        raise ValueError('Invalid route release receipt; refresh the catalog before retrying.')
                state.record(plan, 'delete', action)
                completed = asdict(action)
                if plan.kind == 'move':
                    completed.update(state=receipt['state'], revision=receipt['revision'],
                        state_etag=receipt['state_etag'], etag=receipt.get('etag'))
                elif plan.kind == 'release':
                    completed['state'] = 'detached'
                else:
                    completed['state'] = 'deleted'
                result['pages'].append(completed)
        return result
