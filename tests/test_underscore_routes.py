"""Underscore-preserving canonical routes and unambiguous migration aliases."""

import pytest

from prettynb import Notebook
from prettynb._internal.routes import validate_route
from prettynb.models.components import Link
from prettynb.settings import NotebookSettings, SettingsError


def notebook_at(root, sources, **settings):
    for name in sources:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('#public\n')
    return Notebook(root, settings={'NOTE_NESTED': 'all', **settings}, settings_file='off')


@pytest.mark.parametrize('name', ['__builtins__', '_builtins', 'builtins_', 'a__b', '__'])
def test_underscore_spelling_is_preserved_in_flat_slugs_and_route_segments(name):
    assert Link(name).slugname == name
    assert validate_route('/' + name) == '/' + name


@pytest.mark.parametrize('mode', ['flat', 'hierarchical', 'namespaced'])
def test_distinct_underscore_names_keep_distinct_canonical_routes(tmp_path, mode):
    settings = {'ROUTE_MODE': mode}
    if mode == 'namespaced':
        settings['NOTEBOOK_SLUG'] = 'field-notes'
    names = ['__builtins__.md', '_builtins.md', 'builtins_.md', 'builtins.md']
    nb = notebook_at(tmp_path, names, **settings)
    plan = nb.publication_routes()
    prefix = '/n/field-notes' if mode == 'namespaced' else ''
    assert {entry['route'] for entry in plan['routes']} == {prefix + '/' + name[:-3] for name in names}
    assert all(prefix + '/builtins' not in entry['aliases'] for entry in plan['routes'])
    assert set(plan['legacy_collisions'][prefix + '/builtins']) == set(names)


def test_nested_old_routes_are_offered_only_as_unambiguous_aliases(tmp_path):
    nb = notebook_at(tmp_path, ['tuts/python3/__builtins__.md'], ROUTE_MODE='hierarchical')
    entry, = nb.publication_routes()['routes']
    assert entry['route'] == '/tuts/python3/__builtins__'
    assert entry['title'] == 'tuts/python3/__builtins__'
    assert set(entry['aliases']) == {'/tuts-python3-__builtins__', '/tuts-python3-builtins', '/tuts/python3/builtins'}


def test_old_route_alias_cannot_claim_a_distinct_canonical_note(tmp_path):
    names = ['tuts/python3/__builtins__.md', 'tuts/python3/builtins.md']
    nb = notebook_at(tmp_path, names, ROUTE_MODE='hierarchical')
    plan = nb.publication_routes()
    assert set(plan['legacy_collisions']['/tuts/python3/builtins']) == set(names)
    assert all('/tuts/python3/builtins' not in entry['aliases'] for entry in plan['routes'])


def test_explicit_override_keeps_an_existing_url(tmp_path):
    path = 'tuts/python3/__builtins__.md'
    nb = notebook_at(tmp_path, [path], ROUTE_MODE='hierarchical', PUBLICATION_ROUTES={path: '/tuts/python3/builtins'})
    assert nb.publication_routes()['routes'][0]['route'] == '/tuts/python3/builtins'


def test_underscore_only_name_has_no_empty_old_route_alias(tmp_path):
    nb = notebook_at(tmp_path, ['__.md'], ROUTE_MODE='hierarchical')
    entry, = nb.publication_routes()['routes']
    assert entry['route'] == '/__' and not entry['aliases']


@pytest.mark.parametrize('settings', [
    {'SERVER_NOTEBOOK': 'field_notes'},
    {'ROUTE_MODE': 'namespaced', 'NOTEBOOK_SLUG': 'field_notes'},
])
def test_independent_notebook_identifiers_retain_their_existing_contract(settings):
    with pytest.raises(SettingsError):
        NotebookSettings.from_dict(settings)


def test_namespace_identifier_validation_is_not_widened():
    with pytest.raises(ValueError):
        validate_route('/n/field_notes/page', allow_namespace=True)


def test_prior_aliases_never_claim_reserved_application_routes(tmp_path):
    nb = notebook_at(tmp_path, ['_api.md'], ROUTE_MODE='hierarchical')
    entry, = nb.publication_routes()['routes']
    assert entry['route'] == '/_api' and not entry['aliases']
