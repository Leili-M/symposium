"""Writer: merges host and expert turns into the final script, and revises flagged lines
after a fact-check. (Phase 1 stub: rule-based merge; revisions go through the LLM.)"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from symposium.agents.base import Meter, path
from symposium.config import Config
from symposium.llm import LLM
from symposium.schemas import (
    DialogueTurn,
    FactCheck,
    Note,
    ScriptLine,
    StepResult,
    read_json,
    read_jsonl,
    write_jsonl,
)


class Revision(BaseModel):
    text: str
    note_ids: list[str]


def guess_style(turn: DialogueTurn) -> str:
    if turn.speaker == "host":
        return "curious" if turn.text.rstrip().endswith("?") else "excited"
    return "thoughtful" if turn.note_ids else "neutral"


def merge(turns: list[DialogueTurn]) -> list[ScriptLine]:
    lines = []
    for i, t in enumerate(turns, 1):
        lines.append(
            ScriptLine(
                line_id=f"L{i:03d}",
                seg_id=t.seg_id,
                speaker=t.speaker,
                text=t.text,
                style=guess_style(t),
                pause_after_ms=600 if i < len(turns) and turns[i].seg_id != t.seg_id else 300,
                note_ids=t.note_ids,
            )
        )
    return lines


def revise(lines: list[ScriptLine], check: FactCheck, notes: dict[str, Note], llm: LLM) -> list[ScriptLine]:
    by_id = {line.line_id: line for line in lines}
    for req in check.revision_requests:
        line = by_id.get(req.line_id)
        if line is None:
            continue
        claim = next((c for c in check.claims if c.line_id == req.line_id), None)
        best = notes.get(claim.best_note_id) if claim and claim.best_note_id else None
        fake = {
            "text": best.text if best else line.text,
            "note_ids": [best.note_id] if best else line.note_ids,
        }
        notes_text = "\n".join(f"{n.note_id}: {n.text}" for n in notes.values())
        prompt = (
            f"Rewrite this podcast line so that every fact is supported by the notes. "
            f"Keep the speaker's tone and length.\nLine: {line.text}\n"
            f"Fact-checker: {req.instruction}\nNotes:\n{notes_text}\n"
            'JSON shape: {"text": str, "note_ids": [str]}'
        )
        rev = llm.json("writer", prompt, schema=Revision, fake=fake)
        line.text = rev.text
        line.note_ids = [i for i in rev.note_ids if i in notes]
    return lines


def run(run_dir: Path, cfg: Config, llm: LLM) -> StepResult:
    run_dir = Path(run_dir)
    meter = Meter(llm)
    check_path = path(run_dir, "factcheck")
    script_path = path(run_dir, "script")
    if check_path.exists() and script_path.exists():
        check = read_json(check_path, FactCheck)
        if not check.passed:
            notes = {n.note_id: n for n in read_jsonl(path(run_dir, "notes"), Note)}
            lines = revise(read_jsonl(script_path, ScriptLine), check, notes, llm)
            out = write_jsonl(script_path, lines)
            return meter.result([out], run_dir, message=f"revised {len(check.revision_requests)} line(s)")
    lines = merge(read_jsonl(path(run_dir, "dialogue"), DialogueTurn))
    out = write_jsonl(script_path, lines)
    return meter.result([out], run_dir)
