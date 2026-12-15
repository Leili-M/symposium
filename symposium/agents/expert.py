"""Expert: answers the host from the sourced notes only and records note ids.
(Phase 1 stub: canned answers, or one simple LLM call per question.)"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from symposium.agents.base import Meter, path
from symposium.config import Config
from symposium.llm import LLM
from symposium.schemas import (
    DialogueTurn,
    Note,
    Outline,
    StepResult,
    read_json,
    read_jsonl,
    write_jsonl,
)


class Answer(BaseModel):
    text: str
    note_ids: list[str]


def run(run_dir: Path, cfg: Config, llm: LLM) -> StepResult:
    run_dir = Path(run_dir)
    meter = Meter(llm)
    outline = read_json(path(run_dir, "outline"), Outline)
    notes = {n.note_id: n for n in read_jsonl(path(run_dir, "notes"), Note)}
    host_turns = [t for t in read_jsonl(path(run_dir, "dialogue"), DialogueTurn) if t.speaker == "host"]
    segs = {s.seg_id: s for s in outline.segments}

    turns: list[DialogueTurn] = []
    for q in host_turns:
        turns.append(q)
        seg_notes = [notes[i] for i in segs[q.seg_id].note_ids if i in notes]
        use = seg_notes[(q.turn // 2) % len(seg_notes)] if seg_notes else None
        fake = {
            "text": use.text if use else "We don't know that yet.",
            "note_ids": [use.note_id] if use else [],
        }
        notes_text = "\n".join(f"{n.note_id}: {n.text}" for n in seg_notes)
        prompt = (
            f"You are the expert guest. Answer the host's question in 1-3 sentences using only "
            f"these notes, and list the ids you used. If the notes do not cover it, say so.\n"
            f"Notes:\n{notes_text}\n\nQuestion: {q.text}\n"
            'JSON shape: {"text": str, "note_ids": [str]}'
        )
        ans = llm.json("expert", prompt, schema=Answer, fake=fake)
        valid_ids = [i for i in ans.note_ids if i in notes]
        turns.append(
            DialogueTurn(
                seg_id=q.seg_id, turn=q.turn + 1, speaker="expert", text=ans.text, note_ids=valid_ids
            )
        )
    out = write_jsonl(path(run_dir, "dialogue"), turns)
    return meter.result([out], run_dir)
