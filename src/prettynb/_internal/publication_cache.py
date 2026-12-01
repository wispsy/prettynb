"""Bounded derived HTML; source and link dependencies remain authoritative."""

import hashlib
import json
import os
import re
import tempfile
from collections import OrderedDict
from pathlib import Path

from . import rendering, routes

MAX_BYTES = 32 * 1024 * 1024
MAX_ENTRIES = 10_000
MAX_CONTENT = 2_000_000
_DIGEST = re.compile(r'[a-f0-9]{64}\Z')


def _digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def dependency_key(notebook, note, source_hash, fingerprint):
    dependencies = []
    # Include potential references even in opaque source. Extra invalidations
    # are harmless; omitted dependencies could leave old publication links.
    for target in sorted(set(re.findall(r'(?<!!)\[\[([^]]+)\]\]', note.md))):
        address = target.split('|', 1)[0].split('#', 1)[0].strip()
        if not address:
            continue
        graph, by_path = rendering.link_index(notebook)
        result = graph.resolve(address, source=note.source_path)
        linked = by_path.get(result.path)
        resolved = None
        if linked is not None:
            public = notebook.is_publishable(linked)
            route = routes.route_for(linked, notebook.config).route if public or not notebook.PUB_LNK_ONLY else None
            resolved = route, public
        dependencies.append((target, result.state, result.path, result.candidates, resolved))
    if notebook.config.get('MARKDOWN_BACKEND') == 'python-markdown' and notebook.PUB_LNK_ONLY:
        # The compatibility backend also removes direct-name private links.
        dependencies.extend((link.note, notebook.is_publishable(notebook.notes[link.note])
                             if link.note in notebook.notes else None) for link in note.current_links)
    return _digest(json.dumps([1, note.source_path, source_hash, fingerprint, dependencies], ensure_ascii=False))


class RenderCache:
    def __init__(self):
        self.entries = OrderedDict()
        self.size = 128

    def get(self, key):
        record = self.entries.get(key)
        if record is None:
            return None
        self.entries.move_to_end(key)
        return record[0]

    def put(self, key, content):
        if not isinstance(content, str) or len(content) > MAX_CONTENT:
            return
        record = [key, content, _digest(content)]
        cost = len(json.dumps(record, ensure_ascii=False).encode('utf-8')) + 2
        if cost + 128 > MAX_BYTES:
            return
        previous = self.entries.pop(key, None)
        if previous is not None:
            self.size -= previous[1]
        while self.entries and (self.size + cost > MAX_BYTES or len(self.entries) >= MAX_ENTRIES):
            _, (_, removed) = self.entries.popitem(last=False)
            self.size -= removed
        self.entries[key] = (content, cost)
        self.size += cost

    @classmethod
    def read(cls, root):
        cache = cls()
        path = Path(root) / '.prettynb' / 'render-cache.json'
        try:
            if path.parent.is_symlink() or path.is_symlink():
                return cache
            with path.open('rb') as stream:
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                return cache
            data = json.loads(raw)
            if (not isinstance(data, dict) or set(data) != {'version', 'entries'}
                or type(data['version']) is not int or data['version'] != 1
                or not isinstance(data['entries'], list) or len(data['entries']) > MAX_ENTRIES):
                return cache
            for record in data['entries']:
                if not isinstance(record, list) or len(record) != 3:
                    continue
                key, content, expected = record
                if (isinstance(key, str) and _DIGEST.fullmatch(key) and isinstance(content, str)
                    and len(content) <= MAX_CONTENT and _digest(content) == expected):
                    cache.put(key, content)
        except (OSError, ValueError, UnicodeError):
            return cls()
        return cache

    def write(self, root):
        """Best-effort derived state, saved only after successful publishing."""
        path = Path(root) / '.prettynb' / 'render-cache.json'
        temporary = None
        try:
            if path.parent.is_symlink() or path.is_symlink():
                return
            data = {'version': 1, 'entries': [[key, content, _digest(content)]
                    for key, (content, _) in self.entries.items()]}
            raw = json.dumps(data, ensure_ascii=False).encode('utf-8')
            if len(raw) > MAX_BYTES:
                return
            descriptor, temporary = tempfile.mkstemp(prefix='.render-', suffix='.tmp', dir=path.parent)
            with os.fdopen(descriptor, 'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        except OSError:
            pass
        finally:
            if temporary is not None:
                try:
                    Path(temporary).unlink(missing_ok=True)
                except OSError:
                    pass


def for_notebook(notebook):
    if not hasattr(notebook, '_publication_render_cache'):
        notebook._publication_render_cache = RenderCache.read(notebook.NOTE_PATH)
    return notebook._publication_render_cache


def render(notebook, note, source_hash, fingerprint):
    key = dependency_key(notebook, note, source_hash, fingerprint)
    cache = for_notebook(notebook)
    content = cache.get(key)
    if content is None:
        content = notebook.convert_to_html(note)
        cache.put(key, content)
    return content
