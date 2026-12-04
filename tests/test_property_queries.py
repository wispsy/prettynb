"""Property queries see current values without mutating source or notebook state."""

from datetime import date
from pathlib import Path

import pytest
from prettynb import Notebook, MetadataError


def write(root, name, properties, *, body=''):
    (root / (name + '.md')).write_text(f'# {name}\n\n{body}\n\n## Metadata\n\n```yaml\n{properties}\n```\n')


@pytest.fixture
def notebook(tmp_path):
    write(tmp_path, 'zeta', 'status: active\npriority: 1\ntags: [research, electric]\nshape: {items: [1, true]}')
    write(tmp_path, 'alpha', 'status: active\npriority: true\ntags: [research]', body='#inline')
    write(tmp_path, 'beta', 'status: archived\npriority: 1.0\nempty: null')
    (tmp_path / 'plain.md').write_text('#plain\nNo properties.')
    return Notebook(tmp_path, settings_file='off')


def names(notes):
    return tuple(note.name for note in notes)


def test_queries_match_all_filters_in_source_order_without_replacing_note_mapping(notebook):
    original = notebook.notes
    query = notebook.query
    assert names(query.notes()) == ('alpha', 'beta', 'plain', 'zeta')
    assert names(query.notes(tag=' #RESEARCH ', properties={'status': 'active'})) == ('alpha', 'zeta')
    assert names(query.notes(tags=['research', '#electric'])) == ('zeta',)
    assert names(query.notes(tags='inline')) == ('alpha',)
    assert names(query.notes(properties={'shape': {'items': [1, True]}})) == ('zeta',)
    assert notebook.notes is original and type(notebook.notes) is dict


def test_property_comparisons_distinguish_booleans_integers_floats_missing_and_null(notebook):
    assert names(notebook.query.notes(properties={'priority': 1})) == ('zeta',)
    assert names(notebook.query.notes(properties={'priority': True})) == ('alpha',)
    assert names(notebook.query.notes(properties={'priority': 1.0})) == ('beta',)
    assert names(notebook.query.notes(properties={'empty': None})) == ('beta',)
    assert not notebook.query.notes(properties={'missing': None})
    assert not notebook.query.notes(properties={'status': 'ACTIVE'})
    assert not notebook.query.notes(properties={'shape': {'items': [True, 1]}})


def test_pending_changes_discard_and_explicit_reload_are_reflected_in_held_query(notebook):
    query = notebook.query
    note = notebook.notes['alpha']
    note.md_out = note.md.replace('status: active', 'status: pending')
    assert names(query.notes(properties={'status': 'pending'})) == ('alpha',)
    note.discard_changes()
    assert not query.notes(properties={'status': 'pending'})
    write(Path(notebook.NOTE_PATH), 'alpha', 'status: reloaded')
    notebook.reload()
    assert names(query.notes(properties={'status': 'reloaded'})) == ('alpha',)


def test_queries_are_read_only_and_support_explicit_result_slicing(notebook):
    root = Path(notebook.NOTE_PATH)
    before = {path.name: path.read_bytes() for path in root.iterdir()}
    assert names(notebook.query.notes(limit=2, offset=1)) == ('beta', 'plain')
    assert notebook.query.notes(offset=100) == ()
    assert before == {path.name: path.read_bytes() for path in root.iterdir()}
    assert not (root / '.prettynb').exists()


@pytest.mark.parametrize('kwargs', [
    {'properties': []}, {'properties': {'date': date(2026, 1, 1)}},
    {'properties': {'value': float('inf')}}, {'properties': {1: 'bad'}},
    {'limit': 0}, {'limit': True}, {'offset': -1}, {'tags': ['']}, {'tag': 1}, {'tag': ' # '},
])
def test_invalid_predicates_fail_explicitly(notebook, kwargs):
    with pytest.raises(ValueError):
        notebook.query.notes(**kwargs)


def test_malformed_metadata_does_not_return_partial_results_or_write_state(notebook):
    root = Path(notebook.NOTE_PATH)
    write(root, 'zeta', 'status: active\nstatus: duplicate')
    notebook.reload()
    with pytest.raises(MetadataError, match='duplicate'):
        notebook.query.notes(properties={'status': 'active'})
    assert not (root / '.prettynb').exists()


def test_tag_filters_explain_invalid_metadata_tag_types(notebook):
    write(Path(notebook.NOTE_PATH), 'zeta', 'tags: [research, 1]')
    notebook.reload()
    with pytest.raises(MetadataError, match='tags property'):
        notebook.query.notes(tag='research')
