"""Escaped wiki alias separators in tables retain source and note identity."""

import html
from pathlib import Path

import pytest

from prettynb import Notebook
from prettynb._internal import publication_cache as cache
from prettynb._internal.links import GraphIndex, wiki_targets
from prettynb.markdown import RendererContext, parse_notebook
from prettynb.models.components import Link


@pytest.fixture
def notebook(tmp_path):
    (tmp_path / 'guides').mkdir()
    (tmp_path / 'guides/source.md').write_text('#public\n')
    (tmp_path / 'guides/target.md').write_text('#public\n# Section\n')
    return Notebook(tmp_path, settings={'NOTE_NESTED': 'all', 'ROUTE_MODE': 'hierarchical', 'PUB_LNK_ONLY': True}, settings_file='off')


@pytest.mark.parametrize('backend', ['typed', 'python-markdown'])
@pytest.mark.parametrize('label', ['Alias', r'Name\|with pipe'])
@pytest.mark.parametrize('fragment', ['', '#Section'])
@pytest.mark.parametrize('public', [True, False])
def test_table_aliases_leave_both_cells_and_fragments_intact(notebook, backend, label, fragment, public):
    if not public:
        (Path(notebook.NOTE_PATH) / 'guides/target.md').write_text('Private')
        notebook.reload()
    source = '| Link | Detail |\n| --- | --- |\n| [[target' + fragment + '\\|' + label + ']] | after |\n'
    note = notebook.notes['guides/source']
    note.md_out = source
    notebook.config['MARKDOWN_BACKEND'] = backend
    rendered = notebook.convert_to_html(note)
    assert rendered.count('<td>') == 2
    assert '<td>after</td>' in rendered
    if public:
        assert "href='/guides/target" + fragment.lower() + "'>" + label.replace('\\|', '|') + '</a>' in html.unescape(rendered)
    else:
        assert '<a ' not in rendered
        assert '<td>' + label.replace('\\|', '|') + '</td>' in html.unescape(rendered)
    assert note.md_out == source


def test_escaped_aliases_resolve_in_graph_and_component_lookup(notebook):
    value = r'target#Section\|Alias'
    result = notebook.resolve_link(value, source='guides/source.md')
    assert result.path == 'guides/target.md' and result.heading_state == 'valid'
    link = Link(value)
    assert link.note == 'target' and link.label == 'Alias' and link.subheader == 'Section'
    assert link.resolve(notebook, source='guides/source.md') is notebook.notes['guides/target']


def test_rendering_does_not_rewrite_parsed_source_spans_or_code(notebook):
    source = r'[[target\|Alias]] and `[[target\|Literal]]`'
    document = parse_notebook(source)
    before = document.to_markdown()
    rendered = document.to_html(context=RendererContext(notebook, 'guides/source.md'))
    assert "href='/guides/target'>Alias</a>" in rendered
    assert r'<code>[[target\|Literal]]</code>' in rendered
    assert document.to_markdown() == before == source
    assert document.children[0].children[0].target == r'target\|Alias'


def test_target_spans_exclude_only_the_alias_escape():
    source = r'| [[  target.md \| Label ]] | after |'
    target, = wiki_targets(source)
    assert target.target == 'target.md'
    assert source[:target.target_start] + 'new/target.md' + source[target.target_end:] == r'| [[  new/target.md \| Label ]] | after |'


@pytest.mark.parametrize('value', [r'target\\|Alias', r'target\\\|Alias'])
def test_real_backslashes_in_note_paths_remain_invalid(value):
    graph = GraphIndex({'target.md': 'Target', 'source.md': 'Source'})
    assert graph.resolve(value, source='source.md').state == 'invalid'


def test_escaped_alias_cache_tracks_publication_eligibility(notebook):
    root = Path(notebook.NOTE_PATH)
    (root / 'guides/target.md').write_text('Private')
    (root / 'guides/source.md').write_text('#public\n[[target\\|Alias]]')
    notebook.reload()
    before = cache.render(notebook, notebook.notes['guides/source'], 'same-source', 'same-renderer')
    assert '>Alias</a>' not in before
    (root / 'guides/target.md').write_text('#public\nPublic')
    notebook.reload()
    after = cache.render(notebook, notebook.notes['guides/source'], 'same-source', 'same-renderer')
    assert "href='/guides/target'>Alias</a>" in after


@pytest.mark.parametrize('fragment', ['', '#Section'])
def test_move_preserves_the_escaped_separator_and_table_source(notebook, fragment):
    root = Path(notebook.NOTE_PATH)
    source = b'| Link | Detail |\r\n| --- | --- |\r\n| [[target.md' + fragment.encode() + b'\\|Alias]] | after |\r\n'
    (root / 'guides/source.md').write_bytes(source)
    notebook.reload()
    notebook.initialize_identities()
    notebook.move_note('guides/target', 'guides/renamed')
    assert (root / 'guides/source.md').read_bytes() == source.replace(b'target.md', b'guides/renamed.md')
    assert not notebook.graph_index().diagnostics()


def test_terminal_aliases_use_the_same_target_and_literal_label(notebook):
    from urllib.parse import quote
    from prettynb.commands.pprint import _terminal_html, get_terminal_note
    note = notebook.notes['guides/source']
    note.md_out = '| Link | Detail |\n| --- | --- |\n| [[target\\|Name\\|with pipe]] | after |\n'
    rendered = _terminal_html(note.current_md, note, notebook)
    target = 'prettynb://' + quote(str(Path(notebook.NOTE_PATH) / 'guides/target.md'), safe='/')
    assert 'href="' + target + '">Name|with pipe</a>' in rendered
    output = get_terminal_note(note=note, nb=notebook, width=300)
    assert 'Name|with pipe' in output and 'after' in output
