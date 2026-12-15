"""Researcher: perspectives, sourced notes and the outline.
(Phase 1 stub: canned notes; the outline comes from the LLM, or canned in --fake-llm.)"""

from __future__ import annotations

from pathlib import Path

from symposium.agents.base import Meter, path
from symposium.config import Config
from symposium.llm import LLM
from symposium.schemas import (
    Brief,
    Note,
    Outline,
    StepResult,
    read_json,
    utcnow,
    write_json,
    write_jsonl,
)

PERSPECTIVES = ["curious student", "domain scientist", "sceptic"]


def stub_notes(brief: Brief) -> list[Note]:
    now = utcnow()
    notes = []
    n = 0
    for seg in range(1, brief.segments + 1):
        for _k in range(3):
            n += 1
            p = PERSPECTIVES[(n - 1) % len(PERSPECTIVES)]
            notes.append(
                Note(
                    note_id=f"n{n:03d}",
                    perspective=p,
                    question=f"What should a {p} know about {brief.topic}, part {seg}?",
                    text=f"Stub fact {n} about {brief.topic}, for segment {seg}.",
                    source_url=f"https://example.org/stub/{n}",
                    source_title=f"Stub source {n}",
                    retrieved_at=now,
                )
            )
    return notes


def stub_outline(brief: Brief, notes: list[Note]) -> dict:
    segs = []
    for i in range(brief.segments):
        ids = [x.note_id for x in notes[i * 3 : i * 3 + 3]]
        segs.append(
            {
                "seg_id": f"s{i + 1}",
                "title": f"Part {i + 1} of {brief.topic}",
                "goal": f"Explain part {i + 1} of {brief.topic}.",
                "note_ids": ids,
                "takeaway": f"One clear idea from part {i + 1}.",
            }
        )
    return {"title": f"All about {brief.topic}", "hook": f"Why does {brief.topic} matter?", "segments": segs}


def run(run_dir: Path, cfg: Config, llm: LLM) -> StepResult:
    run_dir = Path(run_dir)
    meter = Meter(llm)
    brief = read_json(path(run_dir, "brief"), Brief)
    notes = stub_notes(brief)
    notes_out = write_jsonl(path(run_dir, "notes"), notes)

    notes_text = "\n".join(f"{x.note_id}: {x.text}" for x in notes)
    prompt = (
        f"Plan a {brief.segments}-segment podcast outline about '{brief.topic}' for a "
        f"{brief.audience} audience. Use only these notes and cite their ids:\n{notes_text}\n\n"
        'JSON shape: {"title": str, "hook": str, "segments": [{"seg_id": "s1", "title": str, '
        '"goal": str, "note_ids": [str], "takeaway": str}]}'
    )
    outline = llm.json("outline", prompt, schema=Outline, fake=lambda: stub_outline(brief, notes))
    outline_out = write_json(path(run_dir, "outline"), outline)
    return meter.result([notes_out, outline_out], run_dir)
