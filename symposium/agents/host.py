"""Host: opening, questions, transitions and recaps for each segment.
(Phase 1 stub: canned turns, or one simple LLM call per segment.)"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from symposium.agents.base import Meter, path
from symposium.config import Config
from symposium.llm import LLM
from symposium.schemas import Brief, DialogueTurn, Outline, StepResult, read_json, write_jsonl


class HostLines(BaseModel):
    lines: list[str]


def run(run_dir: Path, cfg: Config, llm: LLM) -> StepResult:
    run_dir = Path(run_dir)
    meter = Meter(llm)
    brief = read_json(path(run_dir, "brief"), Brief)
    outline = read_json(path(run_dir, "outline"), Outline)
    turns: list[DialogueTurn] = []
    for i, seg in enumerate(outline.segments):
        opener = f"Welcome to Symposium! Today: {brief.topic}. " if i == 0 else "Next up. "
        fake = {
            "lines": [
                f"{opener}{seg.title}: where do we start?",
                f"So what is the key idea in {seg.title.lower()}?",
            ]
        }
        prompt = (
            f"You are the curious host of a two-person podcast about '{brief.topic}'. "
            f"Segment {seg.seg_id}: {seg.title}. Goal: {seg.goal}. "
            f"{'Open the show, then ' if i == 0 else ''}write two short questions for the expert. "
            'JSON shape: {"lines": [str, str]}'
        )
        lines = llm.json("host", prompt, schema=HostLines, temperature=0.7, fake=fake).lines
        for j, text in enumerate(lines[:2]):
            turns.append(DialogueTurn(seg_id=seg.seg_id, turn=2 * j + 1, speaker="host", text=text))
    out = write_jsonl(path(run_dir, "dialogue"), turns)
    return meter.result([out], run_dir)
