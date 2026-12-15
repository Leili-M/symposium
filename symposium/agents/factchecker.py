"""Fact-Checker: labels every factual line against the notes and asks for revisions.
(Phase 1 stub: in --fake-llm mode round 1 always rejects one line, so the revision loop
is exercised; round 2 passes.)"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from symposium.agents.base import Meter, path
from symposium.config import Config
from symposium.llm import LLM
from symposium.schemas import (
    Claim,
    FactCheck,
    Note,
    RevisionRequest,
    ScriptLine,
    StepResult,
    Verdict,
    read_json,
    read_jsonl,
    write_json,
)


class Judgement(BaseModel):
    verdict: Verdict
    reason: str = ""


def run(run_dir: Path, cfg: Config, llm: LLM) -> StepResult:
    run_dir = Path(run_dir)
    meter = Meter(llm)
    out_path = path(run_dir, "factcheck")
    round_no = read_json(out_path, FactCheck).round + 1 if out_path.exists() else 1
    notes = {n.note_id: n for n in read_jsonl(path(run_dir, "notes"), Note)}
    lines = read_jsonl(path(run_dir, "script"), ScriptLine)

    claims: list[Claim] = []
    first_factual = True
    for line in lines:
        if line.speaker != "expert":
            continue
        cited = [notes[i] for i in line.note_ids if i in notes]
        best = cited[0] if cited else None
        reject = round_no == 1 and first_factual
        first_factual = False
        fake = (
            {"verdict": "unsupported", "reason": "Stub rejection to exercise the revision loop."}
            if reject
            else {"verdict": "supported" if cited else "not_factual", "reason": ""}
        )
        notes_text = "\n".join(f"{n.note_id}: {n.text}" for n in (cited or notes.values()))
        prompt = (
            "Is the sentence below supported by the notes? Answer supported, unsupported, "
            "contradicted, or not_factual (no factual claim).\n"
            f"Sentence: {line.text}\nNotes:\n{notes_text}\n"
            'JSON shape: {"verdict": str, "reason": str}'
        )
        j = llm.json("factchecker", prompt, schema=Judgement, fake=fake)
        claims.append(
            Claim(
                line_id=line.line_id,
                claim=line.text,
                verdict=j.verdict,
                best_note_id=best.note_id if best else None,
                reason=j.reason,
            )
        )

    factual = [c for c in claims if c.verdict != "not_factual"]
    supported = sum(c.verdict == "supported" for c in factual)
    bad = [c for c in factual if c.verdict in ("unsupported", "contradicted")]
    check = FactCheck(
        round=round_no,
        passed=not bad,
        support_rate=round(supported / len(factual), 3) if factual else 1.0,
        claims=claims,
        revision_requests=[
            RevisionRequest(line_id=c.line_id, instruction=f"{c.verdict}: {c.reason or 'use the notes'}")
            for c in bad
        ],
    )
    out = write_json(out_path, check)
    status = "ok" if check.passed else "retry"
    return meter.result(
        [out], run_dir, status=status, message=f"round {round_no}, support {check.support_rate}"
    )
