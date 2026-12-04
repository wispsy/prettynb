"""Read-only typed properties from a note's final fenced Metadata section."""

from collections.abc import Mapping
from dataclasses import dataclass
import math
import re
from types import MappingProxyType

import yaml
from yaml.constructor import ConstructorError
from yaml.events import AliasEvent
from yaml.nodes import MappingNode, ScalarNode

from .markdown.dialect import parse_notebook
from .markdown.nodes import CodeBlock, Heading, Text

MAX_CHARACTERS = 65_536
MAX_NODES = 4096
MAX_DEPTH = 16
MAX_SCALAR = 8192
MAX_KEYS = 256
_INTEGER = re.compile(r'[-+]?(?:0|[1-9][0-9]*)\Z')
_FLOAT = re.compile(r'[-+]?(?:(?:[0-9]+\.[0-9]*|\.[0-9]+)(?:[eE][-+]?[0-9]+)?|[0-9]+[eE][-+]?[0-9]+)\Z')
_TAGS = {'tag:yaml.org,2002:' + name for name in ('str', 'null', 'bool', 'int', 'float', 'seq', 'map')}


type PropertyValue = str | bool | int | float | None | tuple[PropertyValue, ...] | Mapping[str, PropertyValue]


class MetadataError(ValueError):
    """A source-positioned metadata diagnostic without the property values."""

    def __init__(self, message, *, source_path=None, line=1, column=1):
        self.source_path, self.line, self.column = source_path, line, column
        super().__init__(f'{source_path or "<note>"}:{line}:{column}: {message}')


class _Loader(yaml.SafeLoader):
    """Safe YAML construction with budgets enforced before object expansion."""

    def __init__(self, stream):
        super().__init__(stream)
        self._metadata_nodes = self._metadata_depth = 0

    def compose_node(self, parent, index):
        event = self.peek_event()
        if isinstance(event, AliasEvent) or getattr(event, 'anchor', None) is not None:
            raise ConstructorError(None, None, 'Metadata anchors and aliases are not supported.', event.start_mark)
        self._metadata_nodes += 1
        if self._metadata_nodes > MAX_NODES or self._metadata_depth >= MAX_DEPTH:
            raise ConstructorError(None, None, 'Metadata exceeds its node or nesting limit.', event.start_mark)
        self._metadata_depth += 1
        try:
            node = super().compose_node(parent, index)
        finally:
            self._metadata_depth -= 1
        if node.tag not in _TAGS:
            raise ConstructorError(None, None, 'Unsupported metadata YAML tag.', node.start_mark)
        if isinstance(node, ScalarNode) and len(node.value) > MAX_SCALAR:
            raise ConstructorError(None, None, 'Metadata scalar exceeds its length limit.', node.start_mark)
        return node

    def construct_mapping(self, node, deep=False):
        if not isinstance(node, MappingNode) or len(node.value) > MAX_KEYS:
            raise ConstructorError(None, None, 'Metadata mapping exceeds its key limit.', node.start_mark)
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=True)
            if not isinstance(key, str) or not key or len(key) > 256:
                raise ConstructorError(None, None, 'Metadata keys must be nonempty strings of at most 256 characters.', key_node.start_mark)
            if key in result:
                raise ConstructorError(None, None, f'Duplicate metadata key {key!r}.', key_node.start_mark)
            result[key] = self.construct_object(value_node, deep=True)
        return result


def _boolean(loader, node):
    if node.value.lower() not in {'true', 'false'}:
        raise ConstructorError(None, None, 'Use true or false for metadata booleans.', node.start_mark)
    return node.value.lower() == 'true'


def _integer(loader, node):
    if len(node.value) > 512:
        raise ConstructorError(None, None, 'Metadata integer exceeds its 512-character limit.', node.start_mark)
    if not _INTEGER.fullmatch(node.value):
        raise ConstructorError(None, None, 'Use a bounded decimal metadata integer.', node.start_mark)
    return int(node.value, 10)


def _float(loader, node):
    if not (_FLOAT.fullmatch(node.value) or _INTEGER.fullmatch(node.value)):
        raise ConstructorError(None, None, 'Use a finite decimal metadata number.', node.start_mark)
    result = float(node.value)
    if not math.isfinite(result):
        raise ConstructorError(None, None, 'Metadata numbers must be finite.', node.start_mark)
    return result


# Isolate the notebook's JSON-compatible scalar rules from global SafeLoader.
_replaced = {'tag:yaml.org,2002:' + name for name in ('bool', 'int', 'float', 'timestamp')}
_Loader.yaml_implicit_resolvers = {key: [(tag, pattern) for tag, pattern in values if tag not in _replaced]
                                   for key, values in yaml.SafeLoader.yaml_implicit_resolvers.items()}
_Loader.add_implicit_resolver('tag:yaml.org,2002:bool', re.compile(r'(?:true|false)\Z', re.I), list('tTfF'))
_Loader.add_implicit_resolver('tag:yaml.org,2002:int', _INTEGER, list('-+0123456789'))
_Loader.add_implicit_resolver('tag:yaml.org,2002:float', _FLOAT, list('-+0123456789.'))
_Loader.add_constructor('tag:yaml.org,2002:bool', _boolean)
_Loader.add_constructor('tag:yaml.org,2002:int', _integer)
_Loader.add_constructor('tag:yaml.org,2002:float', _float)


def freeze(value):
    """Return deeply immutable property values, preserving scalar types."""
    if isinstance(value, Mapping):
        return MappingProxyType({key: freeze(item) for key, item in value.items()})
    if isinstance(value, (tuple, list)):
        return tuple(freeze(item) for item in value)
    return value


def _owned(value):
    if isinstance(value, Mapping):
        return {key: _owned(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_owned(item) for item in value]
    return value


@dataclass(frozen=True)
class Metadata:
    properties: Mapping[str, PropertyValue]
    source_path: str | None = None
    line: int | None = None

    def to_dict(self):
        """Return an owned JSON-compatible copy; edits cannot mutate the note."""
        return _owned(self.properties)


def read_metadata(source: str, *, source_path: str | None = None) -> Metadata:
    """Project metadata without rewriting Markdown or creating notebook state."""
    empty = Metadata(freeze({}), source_path)
    if not re.search(r'^ {0,3}##[ \t]+.*metadata', source, re.M | re.I):
        return empty
    try:
        document = parse_notebook(source)
    except ValueError:
        raise MetadataError('Markdown exceeds parser limits.', source_path=source_path) from None
    headings = [(i, node) for i, node in enumerate(document.children) if isinstance(node, Heading)
                and node.level == 2 and len(node.children) == 1 and isinstance(node.children[0], Text)
                and node.children[0].value.strip().casefold() == 'metadata']
    if not headings:
        return empty
    position, heading = headings[-1]
    def fail(message, line=heading.span.start_line):
        raise MetadataError(message, source_path=source_path, line=line)
    if len(headings) != 1:
        fail('Only one Metadata section is allowed.')
    following = document.children[position + 1:]
    if len(following) != 1 or not isinstance(following[0], CodeBlock) or following[0].language.casefold() not in {'yaml', 'yml'}:
        fail('The final Metadata section must contain exactly one fenced YAML mapping.')
    block = following[0]
    lines = block.source.splitlines()
    opening = re.match(r' {0,3}(`{3,}|~{3,})', lines[0]) if lines else None
    closing = re.fullmatch(r' {0,3}(`{3,}|~{3,})[ \t]*', lines[-1]) if len(lines) > 1 else None
    if not opening or not closing or closing[1][0] != opening[1][0] or len(closing[1]) < len(opening[1]):
        fail('Close the metadata YAML fence before reading properties.', block.span.start_line)
    line = block.span.start_line + 1
    if len(block.body) > MAX_CHARACTERS:
        fail('Metadata exceeds its 65,536-character limit.', line)
    try:
        values = yaml.load(block.body, Loader=_Loader)
    except yaml.YAMLError as error:
        mark = getattr(error, 'problem_mark', None)
        raise MetadataError(getattr(error, 'problem', None) or 'Invalid metadata YAML.', source_path=source_path,
            line=line + (mark.line if mark else 0), column=1 + (mark.column if mark else 0)) from None
    if not isinstance(values, dict):
        fail('Metadata must contain a YAML mapping.', line)
    return Metadata(freeze(values), source_path, line)
