"""Port of the Peaches 0.1.0 text workflow to Function Sequence."""

import json
from pathlib import Path
from typing import TypedDict

from function_sequence import loads
from function_sequence.application import execute
from hidden_moves import Moves, MoveSet
from hidden_moves.adapters import CapabilityCatalog
from hidden_moves.adapters.function_sequence import CapabilityResolver


class TextReport(TypedDict):
    text: str
    words: int
    characters: int


def normalize(text: str) -> str:
    """Collapse Unicode whitespace and casefold text."""
    return " ".join(text.split()).casefold()


def report(text: str) -> TextReport:
    """Report words and Unicode code points in the supplied text."""
    return {"text": text, "words": len(text.split()), "characters": len(text)}


def _workflow_document() -> dict:
    return {
        "schema": 1,
        "name": "text-report",
        "version": "1",
        "steps": [
            {
                "id": "normalize",
                "capability": "text.normalize",
                "arguments": {"object": {"text": {"input": {"name": "text"}}}},
            },
            {
                "id": "report",
                "capability": "text.report",
                "arguments": {"object": {"text": {"ref": {"step": "normalize"}}}},
            },
        ],
        "outputs": {"object": {"report": {"ref": {"step": "report"}}}},
    }


class TextWorkbench:
    """Inspect, run and review the two explicitly selected text operations."""

    def __init__(self, *, resolver_version: str = "prettynb-text-v1"):
        self.resolver_version = resolver_version
        self.workflow = loads(
            json.dumps(_workflow_document()), source="prettynb-tui:text-report"
        )

    def inspect(self):
        return self.workflow.inspect()

    def catalog(self) -> CapabilityCatalog:
        moves = Moves()
        selected = MoveSet("text")
        selected.learn(normalize)
        selected.learn(report)
        moves.registry.register_many(selected.moves())
        return CapabilityCatalog(moves, ("text.normalize", "text.report"))

    def _resolver(self) -> CapabilityResolver:
        return CapabilityResolver(self.catalog(), version=self.resolver_version)

    async def report(
        self,
        text: str,
        *,
        checkpoint: str | Path | None = None,
        resume: bool = False,
        retry: bool = False,
        restart: bool = False,
        pace: str = "auto",
        control=None,
        observer=None,
    ):
        return await execute(
            self.workflow,
            self._resolver(),
            resolver_version=self.resolver_version,
            inputs={"text": text},
            checkpoint=checkpoint,
            resume=resume,
            retry=retry,
            restart=restart,
            pace=pace,
            control=control,
            observer=observer,
        )

    def table(self, texts: list[str]):
        from headless_spreadsheets import Table

        if not isinstance(texts, list) or not 1 <= len(texts) <= 64:
            raise ValueError("Select 1–64 text rows")
        bound = self.workflow.bind(
            self._resolver(), resolver_version=self.resolver_version
        )
        rows = [bound.run({"text": text}).outputs["report"] for text in texts]
        return Table.from_records(rows, columns=("text", "words", "characters"))

    def markdown(self, texts: list[str]) -> str:
        return self.table(texts).to_document().to_markdown()

    def terminal_model(self, text: str, *, checkpoint: str | Path):
        from function_sequence.terminal import WorkflowTerminal

        return WorkflowTerminal(
            self.workflow,
            self._resolver(),
            resolver_version=self.resolver_version,
            checkpoint=checkpoint,
            inputs={"text": text},
        )

    async def review(self, text: str, *, checkpoint: str | Path, **terminal_options):
        from function_sequence.terminal import run_terminal

        return await run_terminal(
            self.workflow,
            self._resolver(),
            resolver_version=self.resolver_version,
            checkpoint=checkpoint,
            inputs={"text": text},
            **terminal_options,
        )
