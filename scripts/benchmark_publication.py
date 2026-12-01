"""Measure local publication planning with simulated read-only remote responses.

Run from an installed checkout: python scripts/benchmark_publication.py
The default fixture publishes one in ten notes and links every note to another.
No real server, notebook, credentials or publication writes are used.
"""

import argparse
import json
import platform
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

from prettynb import Notebook


SERVER_ID = 'a02a9862-f303-41b8-baa0-ef6c1eb04e3f'


def measure(count, public_every=10, check=False):
    with tempfile.TemporaryDirectory(prefix='prettynb-benchmark-') as directory:
        root = Path(directory)
        for index in range(count):
            text = ('#public\n' if index % public_every == 0 else '')
            text += f'# Note {index}\n[[note-{(index + public_every) % count}]]\n'
            (root / f'note-{index}.md').write_text(text, encoding='utf-8')
        start = time.perf_counter()
        notebook = Notebook(root, settings={'API_BASE': 'https://benchmark.invalid'}, settings_file='off')
        load_seconds = time.perf_counter() - start
        inventory = []
        counts = {}
        graph_index, convert, path_open = notebook.graph_index, notebook.convert_to_html, Path.open

        def graph():
            counts['graph_builds'] += 1
            return graph_index()

        def render(note):
            counts['render_calls'] += 1
            return convert(note)

        def opened(path, *args, **kwargs):
            if path.suffix.lower() == '.md':
                counts['markdown_reads'] += 1
            return path_open(path, *args, **kwargs)

        def request(method, path, **kwargs):
            if path.endswith('/capabilities'):
                payload = {'protocol': 'revision-1', 'content_hashes': True, 'checked_publications': True,
                           'checked_images': True, 'single_notebook': True}
            elif path.endswith('/inventory'):
                payload = {'notebook_id': SERVER_ID, 'pages': inventory, 'images': []}
            elif path == '/api/routes/preview':
                payload = {'valid': True, 'conflicts': []}
            else:
                raise AssertionError('Benchmark attempted a publication write')
            return SimpleNamespace(json=lambda: payload)

        notebook.graph_index, notebook.convert_to_html, notebook._api_request = graph, render, request
        result = {'notes': count, 'public_every': public_every, 'load_seconds': round(load_seconds, 4)}
        for phase in ('cold', 'warm'):
            counts.update(graph_builds=0, render_calls=0, markdown_reads=0)
            start = time.perf_counter()
            with patch.object(Path, 'open', opened):
                plan = notebook.prepare_publication()
            result[phase] = {**counts, 'seconds': round(time.perf_counter() - start, 4)}
            result['publications'] = len(plan.pages)
            if check:
                assert counts['graph_builds'] <= 1, 'Repeated notebook graphs in one plan'
                assert counts['render_calls'] == (len(plan.pages) if phase == 'cold' else 0), 'Unexpected cache misses'
                assert counts['markdown_reads'] <= 3 * count, 'Repeated notebook reads in one plan'
            if phase == 'cold':
                inventory.extend({'pub_name': page.name, 'etag': f'"page-{index}"', 'revision': 1,
                    'id': str(UUID(int=index + 1)), 'notebook_id': SERVER_ID, 'title': page.title,
                    'aliases': list(page.aliases), 'source_hash': page.source_hash,
                    'rendered_hash': page.rendered_hash, 'renderer_fingerprint': page.renderer_fingerprint}
                    for index, page in enumerate(plan.pages))
            else:
                assert all(page.action == 'unchanged' for page in plan.pages)
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sizes', type=int, nargs='+', default=[1000, 3000, 10000, 50000])
    parser.add_argument('--public-every', type=int, default=10)
    parser.add_argument('--check', action='store_true', help='Check deterministic graph, read and cache bounds.')
    args = parser.parse_args()
    if args.public_every < 1 or any(size < 1 or (size - 1) // args.public_every + 1 > 10_000 for size in args.sizes):
        parser.error('Choose positive sizes and a publication ratio yielding at most 10,000 pages.')
    print(json.dumps({'python': sys.version.split()[0], 'platform': platform.platform(),
                      'remote': 'simulated', 'cache': 'memory'}), flush=True)
    for size in args.sizes:
        print(json.dumps(measure(size, args.public_every, args.check)), flush=True)


if __name__ == '__main__':
    main()
