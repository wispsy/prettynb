"""Wiki alias escapes shared by notebook lookup, rendering and source edits."""


def unescape_wiki_pipes(value):
    """Decode odd pipe escapes in linear work, retaining path backslashes."""
    parts = value.split("|")
    for position in range(len(parts) - 1):
        part = parts[position]
        escapes = len(part) - len(part.rstrip("\\"))
        if escapes % 2:
            parts[position] = part[:-1]
    return "|".join(parts)
