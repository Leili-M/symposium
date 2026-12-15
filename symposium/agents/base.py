"""Helpers shared by the agents. Every agent module exposes

def run(run_dir: Path, cfg: Config, llm: LLM) -> StepResult
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from symposium.llm import LLM, Usage
from symposium.schemas import FILES, StepResult


def path(run_dir: Path, name: str) -> Path:
    return Path(run_dir) / FILES[name]


class Meter:
    """Counts the LLM usage of one step."""

    def __init__(self, llm: LLM):
        self.llm = llm
        self.start = llm.usage.copy()

    def result(self, outputs: list[Path], run_dir: Path, status="ok", message="") -> StepResult:
        used: Usage = self.llm.usage - self.start
        return StepResult(
            status=status,
            outputs=[str(Path(p).relative_to(run_dir)).replace("\\", "/") for p in outputs],
            llm_calls=used.calls,
            tokens_in=used.tokens_in,
            tokens_out=used.tokens_out,
            message=message,
        )


@contextmanager
def metered(llm: LLM) -> Iterator[Meter]:
    yield Meter(llm)


def words(text: str) -> int:
    return len(text.split())
