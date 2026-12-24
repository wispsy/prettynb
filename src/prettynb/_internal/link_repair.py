"""Exact source edits planned against before/after notebook graphs."""

from collections import defaultdict
from dataclasses import dataclass
import posixpath
from pathlib import PurePosixPath
import re
from urllib.parse import quote, unquote

from .links import _escaped, active_source, wiki_targets


@dataclass(frozen=True)
class Replacement:
    file: str
    output_file: str
    line: int
    before: str
    after: str
    start: int
    end: int

    def preview(self):
        return {"file": self.file, "output_file": self.output_file, "line": self.line,
            "before": self.before, "after": self.after}


@dataclass(frozen=True)
class RepairDiagnostic:
    source: str
    line: int | None
    target: str
    state: str
    candidates: tuple[str, ...]


def target_path(path):
    return PurePosixPath(path).with_suffix("").as_posix()


def _wiki_address(target, wanted, source, graph):
    base = wanted if target.lower().endswith(".md") else target_path(wanted)
    if target.startswith(("./", "../")):
        value = posixpath.relpath(base, posixpath.dirname(source) or ".")
        if not value.startswith("../"):
            value = f"./{value}"
    elif target.startswith("/") or graph.resolve(base, source=source).path != wanted:
        value = "/" + base
    else:
        value = base
    # Some filenames are unrepresentable in wiki syntax. Verify fallback too.
    if graph.resolve(value, source=source).path == wanted:
        return value
    if graph.resolve("/" + base, source=source).path == wanted:
        return "/" + base
    return None


def _markdown_destination(text, start):
    """Locate one inline or reference destination, with balanced parentheses."""
    while start < len(text) and text[start] in " \t":
        start += 1
    if start == len(text):
        return None
    if text[start] == "<":
        end = text.find(">", start + 1)
        if end > start and not any(char in text[start:end] for char in "\r\n"):
            return start + 1, end
        return None
    depth = 0
    for end in range(start, len(text)):
        char = text[end]
        if char.isspace():
            break
        if char == "(" and not _escaped(text, end):
            depth += 1
        if char == ")" and not _escaped(text, end):
            if depth == 0:
                break
            depth -= 1
    else:
        end = len(text)
    return (start, end) if end > start and depth == 0 else None


_MARKDOWN_OPEN = re.compile(r"(?m)^ {0,3}\[(?!\^)[^\]\r\n]+\]:[ \t]*|\[|\]")
_MARKDOWN_END = re.compile(r"""[ \t]*(?:(?:"[^"\r\n]*"|'[^'\r\n]*'|\([^()\r\n]*\))[ \t]*)?\)""")


def _markdown_targets(text, masked):
    brackets = []
    for match in _MARKDOWN_OPEN.finditer(masked):
        token = match[0]
        if _escaped(text, match.start()):
            continue
        if len(token) > 1:
            start = match.end()
            inline = False
        elif token == "[":
            brackets.append(match.start())
            continue
        else:
            if not brackets:
                continue
            brackets.pop()
            start = match.end()
            if masked[start:start + 1] != "(":
                continue
            start += 1
            inline = True
        destination = _markdown_destination(text, start)
        if destination is None:
            continue
        left, right = destination
        close = right + (text[left - 1:left] == "<")
        if inline and not _MARKDOWN_END.match(masked, close):
            continue
        if not masked[left:right].strip():
            continue
        address = re.split(r"[#?]", text[left:right], maxsplit=1)[0]
        if address and not address.startswith("/") and not any(char in address for char in ":\\"):
            yield left, left + len(address), address


def _relative_path(address, source):
    decoded = unquote(address)
    if any(char in decoded for char in ":\\\x00") or decoded.startswith("/"):
        return None
    path = posixpath.normpath(posixpath.join(posixpath.dirname(source), decoded))
    return path if path not in {".", ".."} and not path.startswith(("../", "/")) else None


def repair(before, after, relocations, sources, *, edited=(), assets=None):
    """Render all source edits from a single old graph and a single new graph."""
    changes, diagnostics = [], []
    for source in sources:
        output = relocations.get(source, source)
        text = before.texts[source]
        wiki = tuple(wiki_targets(text))
        by_offset = []

        for link in wiki:
            target = link.target
            if not target or target.startswith("id:"):
                continue
            previous = before.resolve(target, source=source)
            current = after.resolve(target, source=output)
            if previous.state != "resolved":
                if (source != output or any(path in relocations for path in previous.candidates)) and previous.state == "ambiguous":
                    diagnostics.append(RepairDiagnostic(output, link.line, target, "ambiguous", previous.candidates))
                continue
            wanted = relocations.get(previous.path, previous.path)
            if wanted not in after.texts:
                continue
            if current.path == wanted and previous.path == wanted:
                if previous.note_id is not None and current.note_id != previous.note_id:
                    diagnostics.append(RepairDiagnostic(output, link.line, target, "reused-target-path", (wanted,)))
                continue
            if source in edited and current.state == "resolved" and current.path != wanted:
                diagnostics.append(RepairDiagnostic(output, link.line, target, "edited-link-context", (wanted, current.path)))
                continue
            value = _wiki_address(target, wanted, output, after)
            if value is None:
                diagnostics.append(RepairDiagnostic(output, link.line, target, "unrepresentable-target", (wanted,)))
            elif target != value:
                by_offset.append(Replacement(source, output, link.line, target, value,
                    link.target_start, link.target_end))

        masked = active_source(text)
        if wiki:
            masked = list(masked)
            for link in wiki:
                masked[link.start:link.end] = " " * (link.end - link.start)
            masked = "".join(masked)
        for left, right, target in _markdown_targets(text, masked):
            old_target = _relative_path(target, source)
            current_target = _relative_path(target, output)
            wanted = relocations.get(old_target, old_target)
            if not wanted or wanted == current_target:
                continue
            if old_target not in before.texts:
                if source == output or not assets or not assets(old_target):
                    continue
            elif wanted not in after.texts:
                continue
            line = text.count("\n", 0, left) + 1
            if source in edited and (current_target in after.texts or (current_target and assets and assets(current_target))):
                diagnostics.append(RepairDiagnostic(output, line, target, "edited-link-context", (wanted, current_target)))
                continue
            value = posixpath.relpath(wanted, posixpath.dirname(output) or ".")
            if target.startswith("./") and not value.startswith("../"):
                value = "./" + value
            if text[left - 1:left] != "<" or "%" in target:
                value = quote(value, safe="/._~-")
            by_offset.append(Replacement(source, output, line, target, value, left, right))

        changes.extend(sorted(by_offset, key=lambda item: item.start))

    by_file = defaultdict(list)
    for item in changes:
        by_file[item.file].append(item)
    rewritten = {}
    for path, replacements in by_file.items():
        text = before.texts[path]
        pieces, offset = [], 0
        for item in replacements:
            if item.start < offset:
                raise ValueError(f"Overlapping link targets in {path}.")
            pieces.extend((text[offset:item.start], item.after))
            offset = item.end
        pieces.append(text[offset:])
        rewritten[relocations.get(path, path)] = "".join(pieces).encode("utf-8")
    return rewritten, tuple(changes), tuple(diagnostics)
