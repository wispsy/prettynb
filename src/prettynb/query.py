"""Deterministic read-only queries over the notebook's current note values."""

from collections.abc import Mapping
import math

from .metadata import METADATA_OPTIONS, MetadataError, freeze


def _tag(value):
    if not isinstance(value, str) or not value.strip().lstrip('#').strip():
        raise ValueError('Query tags must be nonempty strings.')
    return value.strip().lstrip('#').strip().casefold()


def _filters(properties):
    if properties is None:
        return {}
    if not isinstance(properties, Mapping):
        raise ValueError('Query properties must be a mapping.')
    nodes = 0
    def validate(value, depth=0):
        nonlocal nodes
        nodes += 1
        if nodes > METADATA_OPTIONS.max_nodes or depth > METADATA_OPTIONS.max_depth:
            raise ValueError('Property filters exceed the node or nesting limit.')
        if isinstance(value, Mapping):
            if any(not isinstance(key, str) or not key for key in value):
                raise ValueError('Property filter keys must be nonempty strings.')
            return {key: validate(item, depth + 1) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return tuple(validate(item, depth + 1) for item in value)
        if type(value) in {str, int, bool, type(None)}:
            return value
        if type(value) is float and math.isfinite(value):
            return value
        raise ValueError('Property filters require JSON-compatible scalar, list or mapping values.')
    return freeze(validate(properties))


def _same(actual, expected):
    if isinstance(actual, Mapping) and isinstance(expected, Mapping):
        return actual.keys() == expected.keys() and all(_same(actual[key], expected[key]) for key in expected)
    if isinstance(actual, tuple) and isinstance(expected, tuple):
        return len(actual) == len(expected) and all(_same(left, right) for left, right in zip(actual, expected))
    return type(actual) is type(expected) and actual == expected


def _tags(note, properties):
    result = {_tag(str(tag)) for tag in note.current_tags}
    extra = properties.get('tags', ())
    if extra is None:
        return result
    if isinstance(extra, str):
        extra = (extra,)
    if not isinstance(extra, tuple) or any(not isinstance(tag, str) or not tag.strip().lstrip('#').strip() for tag in extra):
        raise MetadataError('The tags property must be a string or list of nonempty strings.',
            source_path=note.source_path, line=note.metadata.line or 1)
    result.update(_tag(tag) for tag in extra)
    return result


class NotebookQuery:
    """Query loaded/pending values; call notebook.reload() for external edits."""

    def __init__(self, notebook):
        self.notebook = notebook

    def notes(self, *, tag=None, tags=(), properties=None, limit=None, offset=0):
        """Return source-ordered notes matching every tag and property predicate."""
        if type(offset) is not int or offset < 0 or (limit is not None and (type(limit) is not int or limit < 1)):
            raise ValueError('Query offset must be nonnegative and limit must be a positive integer or None.')
        if isinstance(tags, str):
            tags = (tags,)
        if not isinstance(tags, (tuple, list, set, frozenset)) or len(tags) > 100:
            raise ValueError('Query tags require at most 100 strings.')
        wanted = {_tag(value) for value in tags}
        if tag is not None:
            wanted.add(_tag(tag))
        expected = _filters(properties)
        result = []
        for note in sorted(self.notebook.notes.values(), key=lambda note: note.source_path or note.name):
            current = note.properties
            if wanted and not wanted <= _tags(note, current):
                continue
            if all(key in current and _same(current[key], value) for key, value in expected.items()):
                result.append(note)
        return tuple(result[offset:None if limit is None else offset + limit])
