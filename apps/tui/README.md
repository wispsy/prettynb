<table>
  <tr>
    <td valign="middle">
      <img src="https://raw.githubusercontent.com/wispsy/prettynb/main/apps/tui/docs/assets/prettynb-tui-avatar.png" width="75" alt="prettynb-tui mark" />
    </td>
    <td valign="middle">
      <h1>prettynb-tui</h1>
      <a href="https://github.com/wispsy/prettynb/actions/workflows/ci.yml"><img src="https://img.shields.io/badge/CI%20%F0%9F%8D%91-private-blue" alt="CI 🍑 | private" /></a>
      <a href="https://pypi.org/project/prettynb-tui/"><img src="https://img.shields.io/pypi/v/prettynb-tui" alt="pypi | version" /></a>
      <a href="#quickstart"><img src="https://img.shields.io/badge/python-3.14%2B-blue" alt="python | 3.14+" /></a>
    </td>
  </tr>
</table>

## Quickstart

```sh
python -m pip install prettynb-tui
```

In a compatible [Evok](https://github.com/wispsy/evok) project, run
`ev add prettynb-tui` followed by `ev install`.

A separate Python 3.14 application for terminal workflows. It carries forward
the Peaches 0.1.0 Text Workbench over Function Sequence, Hidden Moves, and
Carets. The Pretty Notebook library and web app have their own packages.

Install the opt-in PyPI alpha on Python 3.14:

    python -m pip install prettynb-tui==0.1.0a2

For development, install both source projects from the repository root:

    python -m pip install -e . -e ./apps/tui

The text commands retain the workflow's report, Markdown table, and terminal
review paths:

    prettynb-tui inspect
    prettynb-tui report ' Hello   WORLD ' --checkpoint progress.json --pace function
    prettynb-tui report ' Hello   WORLD ' --checkpoint progress.json --resume
    prettynb-tui markdown --text ' Hello WORLD ' --text ' More words '
    prettynb-tui review ' Hello WORLD ' --checkpoint review.json

Interactive review requires a POSIX terminal. It prompts for both selected
operations. Start new checkpoints in this alpha because the Function Sequence
resolver and fingerprints differ from the original Peaches release.

Local notebook commands expose a small read-only path through existing notebook
operations:

    prettynb-tui search ./notes 'keyword'
    prettynb-tui preview ./notes MyNote
    prettynb-tui move-plan ./notes MyNote.md archive/MyNote.md

The move plan invokes Pretty Notebook's checked dry run. Notebook permissions,
identities and link rules remain those of the underlying API.

The original workbench and release remain available at
[Peaches v0.1.0](https://github.com/wispsy/peaches/tree/v0.1.0). Current work is
tracked under [TUI-01](https://github.com/wispsy/prettynb/issues/280).
