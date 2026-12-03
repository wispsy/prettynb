"""Source-relative wiki links shared by graph lookup and publication."""

import pytest

from prettynb import Notebook
from prettynb._internal import publication_cache as cache
from prettynb._internal.links import GraphIndex


@pytest.fixture
def graph():
    return GraphIndex({
        'tuts/python3/__builtins__.md': 'Index',
        'tuts/python3/__builtins__/zip.md': '# Usage\n',
        '__builtins__/zip.md': 'Root target',
        'tuts/c.md': 'C index',
        'tuts/c/builtins.md': 'C builtins',
        'root.md': 'Root',
    })


@pytest.mark.parametrize('target', [
    '__builtins__/zip', '__builtins__/zip.md', '__builtins__/zip#Usage|zip',
    './__builtins__/zip',
])
def test_nested_paths_resolve_from_the_source_directory(graph, target):
    result = graph.resolve(target, source='tuts/python3/__builtins__.md')
    assert result.state == 'resolved'
    assert result.path == 'tuts/python3/__builtins__/zip.md'
    if '#Usage' in target:
        assert result.heading_state == 'valid'


def test_explicit_root_parent_and_root_fallback_remain_available(graph):
    assert graph.resolve('/__builtins__/zip', source='tuts/python3/__builtins__.md').path == '__builtins__/zip.md'
    assert graph.resolve('__builtins__/zip').path == '__builtins__/zip.md'
    assert graph.resolve('root', source='tuts/c.md').path == 'root.md'
    assert graph.resolve('./root', source='tuts/c.md').state == 'missing'
    assert graph.resolve('../c/builtins', source='tuts/python3/__builtins__.md').path == 'tuts/c/builtins.md'
    assert graph.resolve('c/builtins', source='tuts/c.md').path == 'tuts/c/builtins.md'
    assert graph.resolve('tuts/c/builtins', source='tuts/python3/__builtins__.md').path == 'tuts/c/builtins.md'
    assert graph.resolve('../../../outside', source='tuts/python3/__builtins__.md').state == 'invalid'


def test_bare_names_prefer_local_then_root_then_unique_global_name():
    graph = GraphIndex({'same.md': 'Root', 'left/same.md': 'Local', 'left/source.md': 'Source', 'other/unique.md': 'Unique'})
    assert graph.resolve('same', source='left/source.md').path == 'left/same.md'
    assert graph.resolve('/same', source='left/source.md').path == 'same.md'
    assert graph.resolve('same').path == 'same.md'
    assert graph.resolve('unique', source='left/source.md').path == 'other/unique.md'
    assert graph.resolve('/unique', source='left/source.md').state == 'missing'


def test_local_case_collisions_do_not_fall_back_to_a_root_target():
    graph = GraphIndex({'tuts/index.md': 'Index', 'tuts/topic/Entry.md': 'A', 'tuts/topic/entry.md': 'B', 'topic/Entry.md': 'Root'})
    result = graph.resolve('topic/Entry', source='tuts/index.md')
    assert result.state == 'ambiguous'
    assert result.candidates == ('tuts/topic/Entry.md', 'tuts/topic/entry.md')


@pytest.mark.parametrize('backend', ['typed', 'python-markdown'])
def test_reported_links_render_with_labels_fragments_and_prefix(tmp_path, monkeypatch, backend):
    monkeypatch.setenv('PRETTYNB_SETTINGS', 'off')
    sources = {
        'tuts/python3/__builtins__.md': '#public\n- [[__builtins__/zip#Usage|zip]]\n\n`[[__builtins__/zip]]`\n',
        'tuts/python3/__builtins__/zip.md': '#public\n# Usage\n',
        'tuts/c.md': '#public\n**[[c/builtins|builtins]]**\n',
        'tuts/c/builtins.md': '#public\nC builtins\n',
    }
    for path, source in sources.items():
        file = tmp_path / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(source)
    nb = Notebook(tmp_path, settings={'NOTE_NESTED': 'all', 'ROUTE_MODE': 'hierarchical', 'URL_PREFIX': '/notes', 'MARKDOWN_BACKEND': backend, 'PUB_LNK_ONLY': True})
    note = nb.notes['tuts/python3/__builtins__']
    note.md_out = note.md + '\nPending prose.\n'
    pending = note.md_out
    rendered = nb.convert_to_html(note)
    assert "href='/notes/tuts/python3/__builtins__/zip#usage'>zip</a>" in rendered
    assert '<code>[[__builtins__/zip]]</code>' in rendered
    assert note.md_out == pending
    assert (tmp_path / note.source_path).read_text() == sources[note.source_path]
    assert "href='/notes/tuts/c/builtins'>builtins</a>" in nb.convert_to_html(nb.notes['tuts/c'])
    (tmp_path / 'tuts/python3/__builtins__/zip.md').write_text('#private\n')
    nb.reload(discard_unsaved=True)
    assert '>zip</a>' not in nb.convert_to_html(nb.notes['tuts/python3/__builtins__'])


def test_cached_render_changes_when_a_local_target_shadows_a_root_target(tmp_path, monkeypatch):
    monkeypatch.setenv('PRETTYNB_SETTINGS', 'off')
    (tmp_path / 'guides').mkdir()
    (tmp_path / 'guides/index.md').write_text('#public\n[[entry|Read]]\n')
    (tmp_path / 'entry.md').write_text('#public\nRoot target\n')
    nb = Notebook(tmp_path, settings={'NOTE_NESTED': 'all', 'ROUTE_MODE': 'hierarchical'})
    first = cache.render(nb, nb.notes['guides/index'], 'source-hash', 'fingerprint')
    assert "href='/entry'>Read</a>" in first
    (tmp_path / 'guides/entry.md').write_text('#public\nLocal target\n')
    nb.reload()
    second = cache.render(nb, nb.notes['guides/index'], 'source-hash', 'fingerprint')
    assert "href='/guides/entry'>Read</a>" in second
    assert len(cache.for_notebook(nb).entries) == 2


def test_hub_folder_and_ancestor_resolution_disambiguate_nested_hierarchies():
    from prettynb._internal.links import wiki_targets

    graph = GraphIndex({
        'wiki/index.md': 'Wiki index',
        'tuts/index.md': 'Tuts index',
        'tuts/python3.md': '[[stdlib_module/os|os]]',
        'tuts/python3/stdlib_module/os.md': 'OS hub',
        'tuts/python3/stdlib_module/shelve.md': 'Shelve hub',
        'tuts/python3/stdlib_module/shelve/open.md': '[[shelve/DbfilenameShelf]] [[shelve]] [[index]]',
        'tuts/python3/stdlib_module/shelve/DbfilenameShelf.md': 'Shelf class',
        'tuts/third_party/python3.md': 'Third-party Python',
        'tuts/python3/__builtins__.md': '[[python3]]',
    })
    assert graph._edges is None
    assert graph.resolve('stdlib_module/os', source='tuts/python3.md').path == 'tuts/python3/stdlib_module/os.md'
    assert graph.resolve('shelve/DbfilenameShelf', source='tuts/python3/stdlib_module/shelve/open.md').path == 'tuts/python3/stdlib_module/shelve/DbfilenameShelf.md'
    assert graph.resolve('shelve', source='tuts/python3/stdlib_module/shelve/open.md').path == 'tuts/python3/stdlib_module/shelve.md'
    assert graph.resolve('index', source='tuts/python3/stdlib_module/shelve/open.md').path == 'tuts/index.md'
    assert graph.resolve('python3', source='tuts/python3/__builtins__.md').path == 'tuts/python3.md'
    assert graph.resolve('/wiki/index', source='tuts/python3/stdlib_module/shelve/open.md').path == 'wiki/index.md'
    assert graph._edges is None
    assert not graph.diagnostics()
    assert graph._edges is not None

    targets = [t.target for t in wiki_targets('1. Top\n    - Nested [[stdlib_module/os|os]]\n    [[code_block]]\n')]
    assert targets == ['stdlib_module/os']

