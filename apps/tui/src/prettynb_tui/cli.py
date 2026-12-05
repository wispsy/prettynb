"""Terminal workflow alpha and read-only notebook commands."""

import argparse
import asyncio
import json
import sys
from dataclasses import asdict

from .workbench import TextWorkbench


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="prettynb-tui", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("inspect", help="Inspect the text workflow")
    report = commands.add_parser("report", help="Normalize and report text")
    review = commands.add_parser(
        "review", help="Review the text workflow in the terminal"
    )
    for command in (report, review):
        command.add_argument("text")
        command.add_argument("--checkpoint", required=command is review)
    report.add_argument("--pace", default="auto")
    report.add_argument("--resume", action="store_true")
    recovery = report.add_mutually_exclusive_group()
    recovery.add_argument("--retry", action="store_true")
    recovery.add_argument("--restart", action="store_true")
    markdown = commands.add_parser(
        "markdown", help="Render text reports as a Markdown table"
    )
    markdown.add_argument("--text", action="append", required=True)
    search = commands.add_parser("search", help="Find notes in a local notebook")
    preview = commands.add_parser("preview", help="Preview a local note")
    move = commands.add_parser("move-plan", help="Preview a checked note move")
    for command in (search, preview, move):
        command.add_argument("notebook")
    search.add_argument("query")
    preview.add_argument("note")
    move.add_argument("source")
    move.add_argument("destination")
    return parser


def _notebook_command(args):
    from prettynb import Notebook

    notebook = Notebook.open(args.notebook)
    if args.command == "search":
        return [asdict(hit) for hit in notebook.search(args.query)]
    if args.command == "preview":
        note = notebook.notes.get(args.note)
        if note is None:
            raise ValueError(f"Unknown note {args.note!r}")
        return {"name": args.note, "markdown": note.current_md}
    return notebook.move_note(args.source, args.destination, dry_run=True)


def _dispatch(args):
    if args.command in {"search", "preview", "move-plan"}:
        return _notebook_command(args)
    workbench = TextWorkbench()
    if args.command == "inspect":
        return {"schema": 1, "status": "inspected", "workflow": workbench.inspect()}
    if args.command == "report":
        return asyncio.run(
            workbench.report(
                args.text,
                checkpoint=args.checkpoint,
                resume=args.resume,
                retry=args.retry,
                restart=args.restart,
                pace=args.pace,
            )
        )
    if args.command == "markdown":
        return {
            "schema": 1,
            "status": "rendered",
            "format": "markdown",
            "text": workbench.markdown(args.text),
        }
    return asyncio.run(workbench.review(args.text, checkpoint=args.checkpoint))


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    try:
        result = _dispatch(args)
        if result is not None:
            sys.stdout.buffer.write(
                (json.dumps(result, ensure_ascii=False) + "\n").encode("utf-8")
            )
    except (ValueError, KeyError, OSError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0
