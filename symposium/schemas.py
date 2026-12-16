"""Data contracts between the agents (schema version 1).

Every file an agent reads or writes inside a run folder is one of the models below.
Change this file only together with docs/CONTRACTS.md, and bump SCHEMA_VERSION.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 2

Speaker = Literal["host", "expert"]
Style = Literal["neutral", "curious", "excited", "surprised", "thoughtful", "laughing", "serious"]
# How a line enters the conversation: after the previous one, cutting into it, or as a
# short "mm-hm" from the listener under the other speaker's line.
Delivery = Literal["turn", "interrupt", "backchannel"]
Verdict = Literal["supported", "unsupported", "contradicted", "not_factual"]
SystemId = Literal["B0", "B1", "D", "A1", "A2", "A3"]
Audience = Literal["beginner", "expert"]
EpisodeStyle = Literal["explainer", "debate"]
StepStatus = Literal["pending", "running", "ok", "retry", "failed", "skipped"]

SPEAKERS: tuple[str, ...] = ("host", "expert")
STYLES: tuple[str, ...] = (
    "neutral",
    "curious",
    "excited",
    "surprised",
    "thoughtful",
    "laughing",
    "serious",
)
VERDICTS: tuple[str, ...] = ("supported", "unsupported", "contradicted", "not_factual")


class Contract(BaseModel):
    """Base class: unknown fields are an error, so typos fail at the boundary."""

    model_config = ConfigDict(extra="forbid")


# brief.json ---------------------------------------------------------------------------


class Brief(Contract):
    schema_version: int = SCHEMA_VERSION
    episode_id: str
    topic: str = Field(min_length=1)
    audience: Audience = "beginner"
    style: EpisodeStyle = "explainer"
    target_minutes: float = Field(gt=0, le=60)
    segments: int = Field(ge=1, le=12)
    language: str = "en"
    user_sources: list[str] = Field(default_factory=list)


# notes.jsonl --------------------------------------------------------------------------


class Note(Contract):
    note_id: str = Field(pattern=r"^n\d{3,}$")
    perspective: str
    question: str
    text: str = Field(min_length=1)
    source_url: str
    source_title: str
    retrieved_at: datetime


# outline.json -------------------------------------------------------------------------


class Segment(Contract):
    seg_id: str = Field(pattern=r"^s\d+$")
    title: str
    goal: str
    note_ids: list[str] = Field(default_factory=list)
    takeaway: str


class Outline(Contract):
    title: str
    hook: str
    segments: list[Segment] = Field(min_length=1)


# dialogue_raw.jsonl -------------------------------------------------------------------


class DialogueTurn(Contract):
    seg_id: str
    turn: int = Field(ge=1)
    speaker: Speaker
    text: str = Field(min_length=1)
    note_ids: list[str] = Field(default_factory=list)


# script.jsonl -------------------------------------------------------------------------


class ScriptLine(Contract):
    line_id: str = Field(pattern=r"^L\d{3,}$")
    seg_id: str
    speaker: Speaker
    text: str = Field(min_length=1)
    style: Style = "neutral"
    pause_after_ms: int = Field(default=300, ge=0, le=5000)
    note_ids: list[str] = Field(default_factory=list)
    delivery: Delivery = "turn"


# factcheck.json -----------------------------------------------------------------------


class Claim(Contract):
    line_id: str
    claim: str
    verdict: Verdict
    best_note_id: str | None = None
    reason: str = ""


class RevisionRequest(Contract):
    line_id: str
    instruction: str


class FactCheck(Contract):
    round: int = Field(ge=1)
    passed: bool
    support_rate: float = Field(ge=0, le=1)
    claims: list[Claim] = Field(default_factory=list)
    revision_requests: list[RevisionRequest] = Field(default_factory=list)


# audio/timings.json -------------------------------------------------------------------


class LineTiming(Contract):
    line_id: str
    speaker: Speaker
    start_s: float = Field(ge=0)
    end_s: float = Field(ge=0)
    file: str


class Timings(Contract):
    sample_rate: int
    voices: dict[str, str]
    lines: list[LineTiming]
    duration_s: float | None = None
    loudness_lufs: float | None = None
    speaker_gain_db: dict[str, float] = Field(default_factory=dict)


# manifest.json ------------------------------------------------------------------------


class StepRecord(Contract):
    name: str
    status: StepStatus = "pending"
    started_at: datetime | None = None
    finished_at: datetime | None = None
    outputs: list[str] = Field(default_factory=list)
    llm_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    message: str = ""


class Manifest(Contract):
    schema_version: int = SCHEMA_VERSION
    episode_id: str
    system: SystemId = "D"
    topic: str
    fake_llm: bool = False
    models: dict[str, str] = Field(default_factory=dict)
    config: dict = Field(default_factory=dict)
    created_at: datetime
    status: StepStatus = "running"
    producer_summary: str = ""
    steps: list[StepRecord] = Field(default_factory=list)
    llm_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0

    def step(self, name: str) -> StepRecord:
        for s in self.steps:
            if s.name == name:
                return s
        rec = StepRecord(name=name)
        self.steps.append(rec)
        return rec


# Result returned by every agent's run() -----------------------------------------------


class StepResult(Contract):
    status: Literal["ok", "retry", "failed"]
    outputs: list[str] = Field(default_factory=list)
    llm_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    message: str = ""


# File names inside a run folder -------------------------------------------------------

FILES = {
    "brief": "brief.json",
    "notes": "notes.jsonl",
    "outline": "outline.json",
    "dialogue": "dialogue_raw.jsonl",
    "script": "script.jsonl",
    "factcheck": "factcheck.json",
    "timings": "audio/timings.json",
    "show_notes": "show_notes.md",
    "manifest": "manifest.json",
}

# Read and write helpers ---------------------------------------------------------------

M = TypeVar("M", bound=BaseModel)


def utcnow() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def write_json(path: Path, obj: BaseModel) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(obj.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def read_json(path: Path, model: type[M]) -> M:
    return model.model_validate_json(path.read_text(encoding="utf-8"))


def write_jsonl(path: Path, items: Iterable[BaseModel]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for item in items:
            f.write(item.model_dump_json() + "\n")
    return path


def read_jsonl(path: Path, model: type[M]) -> list[M]:
    out = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                out.append(model.model_validate_json(line))
            except Exception as e:
                raise ValueError(f"{path.name} line {i}: {e}") from e
    return out


def dump(obj: BaseModel) -> dict:
    return json.loads(obj.model_dump_json())
