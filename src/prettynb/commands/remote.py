"""Remote content lifecycle commands; mutation requires explicit application."""

from escape_colors import ansi_print, cyan, green, red, reset, yellow
from expose_interface import CommandError, Context, Interface, argument, flag, option

from prettynb._internal import http
from prettynb._internal.cli_tools import limit_value, offset_value

remote = Interface('remote', description='Inspect and manage remote publications with checked revisions.')


def _print_action(action, message):
    color = {'delete': red, 'release': red, 'conflict': red, 'move': yellow,
             'public': green, 'deleted': yellow}.get(action, cyan)
    ansi_print(f'{color}{action}:{reset}', end=' ')
    print(message)


def _run(context, action, output_json=False):
    from prettynb.cli import _open_publication_notebook, _json_echo
    try:
        nb = _open_publication_notebook(context)
        report = action(nb)
        if output_json:
            _json_echo(report, nb)
        else:
            records = report.get('pages', [])
            print(f"{report.get('operation', 'remote')}: {report.get('page_count', len(records))} publications" + (' (preview)' if report.get('dry_run', True) else ' (applied)'))
            for record in records:
                name = record.get('name', record.get('pub_name', ''))
                previous = record.get('previous_name')
                action = record.get('action', record.get('state', 'public'))
                destination = f'{previous} -> {name}' if previous else name
                detail = f" — {record['detail']}" if record.get('detail') else ''
                _print_action(action, destination + detail)
                if record.get('released_routes'):
                    print('  URL claims: ' + ', '.join(record['released_routes']))
            if report.get('truncated'):
                print(f"More entries: use --offset {report['offset'] + report['limit']}.")
            if 'conflict_count' in report:
                print(f"{report['conflict_count']} conflicts across the complete plan.")
        return report
    except http.RequestException as error:
        raise CommandError(f'Remote operation failed: {error}') from error
    except (ValueError, OSError, RuntimeError) as error:
        raise CommandError(str(error)) from error


def _apply(nb, plan, apply, dry_run, limit=200, offset=0):
    if apply and dry_run:
        raise ValueError('Choose --apply or --dry-run, not both.')
    return nb.remote.execute(plan) if apply else plan.preview(limit=limit, offset=offset)


@remote.program(name='list')
@flag('--deleted', help='Include retained deleted catalog entries (requires server support).')
@flag('--json', dest='output_json')
@option('--limit', type=limit_value, default=200)
@option('--offset', type=offset_value, default=0)
def list_pages(context: Context, *, deleted: bool = False, output_json: bool = False, limit=200, offset=0):
    """List checked public inventory, optionally including retained identities."""
    return _run(context, lambda nb: nb.remote.list(include_deleted=deleted, limit=limit, offset=offset), output_json)


@remote.program(name='diff')
@flag('--json', dest='output_json')
@flag('--conflicts-only')
@flag('--accept-remote')
@option('--limit', type=limit_value, default=200)
@option('--offset', type=offset_value, default=0)
@option('--directory')
def diff(context: Context, *, output_json: bool = False, conflicts_only: bool = False, accept_remote: bool = False, limit=200, offset=0, directory=None):
    """Compare local publications with remote state without writing."""
    return _run(context, lambda nb: nb.remote.diff(limit=limit, offset=offset, conflicts_only=conflicts_only, accept_remote=accept_remote, directory=directory), output_json)


@remote.program(name='move')
@argument('previous_name')
@argument('name')
@flag('--restore', help='Explicitly expose the retained body when recovering a deleted page.')
@flag('--apply', help='Apply the freshly checked move; otherwise preview only.')
@flag('--dry-run')
@flag('--json', dest='output_json')
def move(context: Context, previous_name, name, *, restore: bool = False, apply: bool = False, dry_run: bool = False, output_json: bool = False):
    """Move one canonical publication identity, retaining old URLs and history."""
    return _run(context, lambda nb: _apply(nb, nb.remote.plan_move(previous_name, name, restore=restore), apply, dry_run), output_json)


@remote.program(name='delete')
@argument('name')
@flag('--release-route', help='Release the canonical URL and all aliases while retaining history.')
@flag('--apply', help='Unpublish the checked page; otherwise preview only.')
@flag('--dry-run')
@flag('--json', dest='output_json')
def delete(context: Context, name, *, release_route: bool = False, apply: bool = False,
           dry_run: bool = False, output_json: bool = False):
    """Unpublish one page, optionally freeing every URL it owns."""
    return _run(context, lambda nb: _apply(nb, nb.remote.plan_delete(name, release_route=release_route),
                                            apply, dry_run), output_json)


@remote.program(name='prune')
@flag('--apply', help='Unpublish checked remote pages absent from local route claims.')
@flag('--dry-run')
@flag('--json', dest='output_json')
@option('--directory')
@option('--limit', type=limit_value, default=200)
@option('--offset', type=offset_value, default=0)
def prune(context: Context, *, apply: bool = False, dry_run: bool = False, output_json: bool = False, directory=None, limit=200, offset=0):
    """Preview or apply remote-only cleanup without uploading local changes."""
    return _run(context, lambda nb: _apply(nb, nb.remote.plan_prune(directory=directory), apply, dry_run, limit, offset), output_json)
