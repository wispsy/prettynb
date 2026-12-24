# API and CLI reference

This reference documents the current checkout's selected public entry points.
Tutorials explain the workflows in [settings](settings.md),
[editing](editing.md), [links](links.md), [identities](identities.md), and
[checked publishing](checked-publishing.md). API signatures and command help
below are generated from the package itself when the documentation is built.

## Notebook

Import the notebook with `from prettynb import Notebook`. Opening an existing path
leaves an uninitialized notebook without identity state. `Notebook.open(path)`
and `nb.open()` reconcile an existing catalog by default. Pass `reconcile=False`
for a read-only open.

```{eval-rst}
.. autoclass:: prettynb.Notebook
   :members: get, reload, generate_note, get_tagged, search, navigation_index, traversal, resolve_link, graph_index, rename_note, move_note, initialize_identities, identity_status, plan_reconciliation, apply_reconciliation, publication_routes, prepare_publication, execute_publication, post_favicon
```

## Note

Get notes from a notebook; for type imports use `from prettynb import Note`.
Loaded Markdown and pending Markdown are distinct. Saving checks the source
file for concurrent changes and returns the refreshed note.

```{eval-rst}
.. autoclass:: prettynb.Note
   :members: current_md, md_out, is_unsaved, discard_changes, save
```

## Settings

```{eval-rst}
.. autoclass:: prettynb.NotebookSettings
```

```{eval-rst}
.. autoexception:: prettynb.SettingsError
```

## Search and navigation

```{eval-rst}
.. autoclass:: prettynb.SearchHit

.. autoclass:: prettynb.NavigationIndex
   :members: directory, entry, breadcrumbs, outline, backlinks, neighbors, related

.. autoclass:: prettynb.NavigationHistory
   :members: visit, current, back, forward
```

## CLI overview

Select a notebook before the command with `--notebook PATH` or `--profile NAME`.
Command help reads the command registry without opening or modifying a notebook.

```{prettynb-cli-help}
```

## Editing commands

```{prettynb-cli-help} note
```

```{prettynb-cli-help} note edit
```

## Publication and favicon

```{prettynb-cli-help} publish apply
```

```{prettynb-cli-help} publish settings
```

```{prettynb-cli-help} publish favicon
```

### VPS deployment

See [VPS setup and upgrades](vps-deployment.md). Commands generate inspectable
bundles and read-only diagnostics without opening a notebook.

```{prettynb-cli-help} deploy
```

```{prettynb-cli-help} deploy upgrade
```
