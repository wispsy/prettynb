"""Typed metadata stays bounded, source-aware and independent of note writes."""

from pathlib import Path

import pytest
import yaml
from prettynb import Notebook, MetadataError
from prettynb.metadata import read_metadata


def source(body, *, newline='\n'):
    return ('# Example\n\n## Metadata\n\n```yaml\n' + body + '\n```\n').replace('\n', newline)


def test_typed_properties_are_deeply_immutable_and_json_copy_is_owned():
    metadata = read_metadata(source('type: species\ndex: 25\nactive: true\nratio: 1.5\nempty: null\ntypes: [Electric]\nlinks:\n  evolves_to: "[[next]]"'), source_path='example.md')
    properties = metadata.properties
    assert properties['dex'] == 25 and type(properties['dex']) is int
    assert properties['active'] is True and type(properties['ratio']) is float
    assert properties['empty'] is None and properties['types'] == ('Electric',)
    assert properties['links']['evolves_to'] == '[[next]]'
    with pytest.raises(TypeError):
        properties['dex'] = 26
    with pytest.raises(TypeError):
        properties['links']['evolves_to'] = 'changed'
    copied = metadata.to_dict()
    copied['types'].append('Other')
    assert properties['types'] == ('Electric',) and metadata.line == 6


def test_dates_leading_zero_identifiers_and_yaml11_words_stay_strings():
    metadata = read_metadata(source('date: 2026-12-03\nidentifier: 0025\non: yes\noff: no\nclock: 12:30\nscientific: 1e3'))
    assert metadata.to_dict() == {'date': '2026-12-03', 'identifier': '0025', 'on': 'yes', 'off': 'no', 'clock': '12:30', 'scientific': 1000.0}
    assert yaml.safe_load('on: yes') == {True: True}, 'Global YAML resolution must remain unchanged.'


def test_notes_without_metadata_and_headings_inside_literals_have_empty_properties():
    assert not read_metadata('# Title\nText').properties
    assert not read_metadata('```text\n## Metadata\n```\n').properties
    assert not read_metadata('## Metadata examples\n```yaml\na: 1\n```\n').properties


@pytest.mark.parametrize('body,reason', [
    ('value: 1\nvalue: 2', 'Duplicate'),
    ('nested: {value: 1, value: 2}', 'Duplicate'),
    ('true: value', 'keys must'),
    ('value: &anchor [1, 2]', 'anchors'),
    ('value: *missing', 'aliases'),
    ('value: !!python/object/apply:os.system ["echo blocked"]', 'Unsupported'),
    ('value: !!binary YWJj', 'Unsupported'),
    ('value: !!timestamp 2026-12-03', 'Unsupported'),
    ('value: !!float .inf', 'finite'),
    ('value: 1e999', 'finite'),
    ('value: !!bool yes', 'true or false'),
    ('value: !!int 012', 'decimal'),
    ('[one, two]', 'mapping'),
    ('null', 'mapping'),
    ('---\na: 1\n---\nb: 2', 'another document'),
])
def test_invalid_or_unsafe_metadata_is_rejected_with_source_position(body, reason):
    with pytest.raises(MetadataError, match=reason) as caught:
        read_metadata(source(body), source_path='folder/example.md')
    assert caught.value.source_path == 'folder/example.md'
    assert caught.value.line >= 6 and caught.value.column >= 1


def test_duplicate_key_diagnostic_identifies_the_original_source_line():
    with pytest.raises(MetadataError) as caught:
        read_metadata(source('value: 1\nvalue: 2', newline='\r\n'), source_path='example.md')
    assert caught.value.line == 7 and caught.value.column == 1


@pytest.mark.parametrize('body', [
    'value: ' + 'x' * 8193,
    'value: ' + '9' * 513,
    'value: ' + '[' * 17 + '0' + ']' * 17,
    'value: [' + ','.join('0' for _ in range(5000)) + ']',
    '\n'.join(f'key_{index}: 1' for index in range(257)),
    '\n'.join('#' + 'x' * 1000 for _ in range(66)),
])
def test_metadata_resource_budgets_are_enforced_before_expansion(body):
    with pytest.raises(MetadataError, match='limit'):
        read_metadata(source(body))


@pytest.mark.parametrize('text', [
    '## Metadata\n```yaml\na: 1\n',
    '## Metadata\n```yaml\na: 1\n```\n## Later\nBody',
    '## Metadata\nExplanation\n```yaml\na: 1\n```',
    '## Metadata\n```yaml\na: 1\n```\n## Metadata\n```yaml\nb: 2\n```',
])
def test_metadata_boundary_is_explicit_and_complete(text):
    with pytest.raises(MetadataError):
        read_metadata(text)


def test_pending_edits_refresh_properties_without_writing_or_initializing_state(tmp_path):
    path = tmp_path / 'example.md'
    original = source('status: active\ntags: [public]')
    path.write_bytes(original.encode())
    notebook = Notebook(tmp_path, settings_file='off')
    note = notebook.notes['example']
    assert note.properties['status'] == 'active'
    assert not notebook.is_publishable(note), 'Metadata does not silently change publication eligibility.'
    note.md_out = source('status: pending')
    assert note.properties['status'] == 'pending'
    note.discard_changes()
    assert note.properties['status'] == 'active'
    assert path.read_bytes() == original.encode() and not (tmp_path / '.prettynb').exists()
    assert note.metadata.source_path == 'example.md'
