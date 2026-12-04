"""Read-only typed properties from a note's final fenced Metadata section."""

from collections.abc import Mapping
from dataclasses import dataclass
import re
from types import MappingProxyType

from parse_yaml import ParseError, ParseOptions, loads

from .markdown.dialect import parse_notebook
from .markdown.nodes import CodeBlock, Heading, Text

METADATA_OPTIONS = ParseOptions(
    scalar_schema="decimal",
    max_characters=65_536,
    max_nodes=4096,
    max_depth=16,
    max_scalar_characters=8192,
    max_mapping_keys=256,
    max_key_characters=256,
    max_numeric_characters=512,
)

type PropertyValue = str | bool | int | float | None | tuple[PropertyValue, ...] | Mapping[str, PropertyValue]


class MetadataError(ValueError):
    """A source-positioned metadata diagnostic without the property values."""

    def __init__(self, message, *, source_path=None, line=1, column=1):
        self.source_path, self.line, self.column = source_path, line, column
        super().__init__(f'{source_path or "<note>"}:{line}:{column}: {message}')


def _has_empty_key(value):
    if isinstance(value, dict):
        return "" in value or any(_has_empty_key(item) for item in value.values())
    if isinstance(value, list):
        return any(_has_empty_key(item) for item in value)
    return False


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
    try:
        values = loads(block.body, options=METADATA_OPTIONS)
    except ParseError as error:
        raise MetadataError(error.message, source_path=source_path,
            line=line + error.line - 1, column=error.column) from None
    if not isinstance(values, dict):
        fail('Metadata must contain a YAML mapping.', line)
    if _has_empty_key(values):
        fail('Metadata keys must be nonempty strings.', line)
    return Metadata(freeze(values), source_path, line)
