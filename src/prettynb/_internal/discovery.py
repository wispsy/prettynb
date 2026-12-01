"""Notebook-relative discovery exclusions and publication selection."""

from pathlib import Path


def relative_path(value):
    if (not isinstance(value, str) or not value or value.startswith('/') or '\\' in value
        or ':' in value or any(ord(char) < 32 for char in value)
        or any(part in {'', '.', '..'} for part in value.split('/'))):
        raise ValueError('Select a notebook-relative path without empty, dot or parent segments.')
    return value


def exclusions(config):
    values = config.get('NOTE_EXCLUDE', [])
    if not isinstance(values, list):
        raise ValueError('NOTE_EXCLUDE must be a list of notebook-relative paths.')
    return tuple(relative_path(value) for value in values)


def excluded(source_path, paths):
    return any(source_path == path or source_path.startswith(path + '/') for path in paths)


def selected(source_path, directory):
    return directory is None or source_path.startswith(directory + '/')


def policy(notebook):
    return notebook.config.get('NOTE_NESTED', 'flat'), exclusions(notebook.config)


def publication_directory(notebook, directory, prune=False):
    paths = exclusions(notebook.config)
    if directory is None:
        if prune and paths:
            raise ValueError('Pruning with discovery exclusions requires a directory-scoped checked plan.')
        return None
    relative_path(directory)
    root = Path(notebook.NOTE_PATH).resolve()
    target = (root / directory).resolve()
    if not target.is_relative_to(root) or not target.is_dir():
        raise ValueError('Publication directory must be an existing directory inside the notebook.')
    if excluded(directory, paths):
        raise ValueError('Publication directory is excluded from notebook discovery.')
    return directory


def may_prune(notebook, directory, receipts, name):
    paths = exclusions(notebook.config)
    if directory is None:
        return not paths
    source = receipts.get(name, {}).get('source_path')
    return source is not None and selected(source, directory) and not excluded(source, paths)
