"""Fact-Checker: checks every line of the script against the research notes.

1. Claim splitting, one call per segment: every checkable factual claim in the segment's
   lines, host lines included. Questions, reactions, opinions and "we don't know" lines
   have no claims, so they never count toward the support rate.
2. For each claim the note search (embeddings + reranker) finds the best candidate notes,
   always including the notes the line cites.
3. Verdicts, one call per segment, with a strict rule: "supported" only if a note states
   the claim; a related note about something else is "unsupported".
Later rounds re-check only the lines that were revised and keep the other verdicts.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, Field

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
    read_json,
    read_jsonl,
    write_json,
)
from symposium.tools.notes import NoteIndex

CANDIDATES = 4

SYSTEM = (
    "You are a strict fact-checker for a podcast that must only say what its research "
    "supports. Judge each claim only against the notes given with it, never against your own "
    "knowledge. 'supported': a note states the claim (paraphrase is fine, but numbers, dates, "
    "names, places and causes must match; two of the listed notes together may support it). "
    "'contradicted': a note says something incompatible. "
    "'unsupported': otherwise, including when a note is on a related but different point "
    "(for example the claim is about Europe and the note about the Ottoman Empire)."
)


class ExtractedClaim(BaseModel):
    line_id: str
    claim: str


class Extracted(BaseModel):
    claims: list[ExtractedClaim] = Field(default_factory=list)


class Judged(BaseModel):
    i: int
    verdict: str
    note_id: str | None = None
    reason: str = ""


class Judgements(BaseModel):
    verdicts: list[Judged] = Field(default_factory=list)


def extract_claims(lines: list[ScriptLine], llm: LLM) -> list[ExtractedClaim]:
    listing = "\n".join(f"{x.line_id} {x.speaker.upper()}: {x.text}" for x in lines)
    prompt = (
        "List every checkable factual claim in these podcast lines, one short self-contained "
        "sentence each, with the line id it comes from. Include claims made by the host, also "
        'facts a host question takes for granted ("warping spacetime with a laser?" claims '
        "that a laser warps spacetime). Skip open questions, greetings, reactions, opinions, "
        "and statements that something is unknown.\n"
        f"{listing}\n"
        'JSON shape: {"claims": [{"line_id": str, "claim": str}]}'
    )
    fake = {"claims": [{"line_id": x.line_id, "claim": x.text} for x in lines if x.speaker == "expert"]}
    got = llm.json("factchecker", prompt, schema=Extracted, system=SYSTEM, fake=fake).claims
    ids = {x.line_id for x in lines}
    return [c for c in got if c.line_id in ids and c.claim.strip()]


def judge(
    claims: list[ExtractedClaim],
    lines: dict[str, ScriptLine],
    index: NoteIndex,
    llm: LLM,
    reject_first: bool,
) -> list[Claim]:
    if not claims:
        return []
    cands = [index.search(c.claim, k=CANDIDATES, prefer=lines[c.line_id].note_ids) for c in claims]
    blocks = []
    for i, (c, notes) in enumerate(zip(claims, cands, strict=True)):
        listing = "\n".join(f"   {n.note_id}: {n.text}" for n in notes) or "   (no notes)"
        blocks.append(f"[{i}] {c.claim}\n{listing}")
    prompt = (
        "Give a verdict for each numbered claim using only the notes listed under it, and the id "
        "of the note that decides it.\n\n" + "\n\n".join(blocks) + "\n\n"
        'JSON shape: {"verdicts": [{"i": int, "verdict": "supported"|"unsupported"|"contradicted", '
        '"note_id": str|null, "reason": str}]}'
    )
    fake = {
        "verdicts": [
            {
                "i": i,
                "verdict": "unsupported" if (reject_first and i == 0) else "supported",
                "note_id": notes[0].note_id if notes else None,
                "reason": "Stub rejection to exercise the revision loop."
                if (reject_first and i == 0)
                else "",
            }
            for i, notes in enumerate(cands)
        ]
    }
    got = {
        v.i: v for v in llm.json("factchecker", prompt, schema=Judgements, system=SYSTEM, fake=fake).verdicts
    }
    out = []
    for i, (c, notes) in enumerate(zip(claims, cands, strict=True)):
        v = got.get(i)
        verdict = (
            v.verdict if v and v.verdict in ("supported", "unsupported", "contradicted") else "unsupported"
        )
        ids = [n.note_id for n in notes]
        best = v.note_id if v and v.note_id in ids else (ids[0] if ids else None)
        reason = (v.reason if v else "") or ("no verdict returned" if not v else "")
        out.append(Claim(line_id=c.line_id, claim=c.claim, verdict=verdict, best_note_id=best, reason=reason))
    return out


def check(run_dir: Path, cfg: Config, llm: LLM) -> FactCheck:
    out_path = path(run_dir, "factcheck")
    prev = read_json(out_path, FactCheck) if out_path.exists() else None
    round_no = prev.round + 1 if prev else 1
    notes = read_jsonl(path(run_dir, "notes"), Note)
    lines = read_jsonl(path(run_dir, "script"), ScriptLine)
    by_id = {x.line_id: x for x in lines}
    index = NoteIndex(notes, llm)

    if prev:  # re-check only the revised lines
        recheck = {r.line_id for r in prev.revision_requests}
        kept = [c for c in prev.claims if c.line_id not in recheck and c.line_id in by_id]
        todo = [x for x in lines if x.line_id in recheck]
    else:
        kept, todo = [], lines

    def check_segment(i: int, seg_id: str) -> list[Claim]:
        seg_lines = [x for x in todo if x.seg_id == seg_id]
        extracted = extract_claims(seg_lines, llm)
        reject = llm.fake and round_no == 1 and i == 0
        return judge(extracted, by_id, index, llm, reject_first=reject)

    seg_ids = list(dict.fromkeys(x.seg_id for x in todo))
    claims: list[Claim] = list(kept)
    with ThreadPoolExecutor(max_workers=max(1, len(seg_ids))) as pool:  # segments are independent
        for part in pool.map(check_segment, range(len(seg_ids)), seg_ids):
            claims += part

    order = {x.line_id: i for i, x in enumerate(lines)}
    claims.sort(key=lambda c: order.get(c.line_id, 0))
    bad = [c for c in claims if c.verdict in ("unsupported", "contradicted")]
    requests: dict[str, list[str]] = {}
    for c in bad:
        requests.setdefault(c.line_id, []).append(
            f"{c.verdict}: '{c.claim}'" + (f" ({c.reason})" if c.reason else "")
        )
    supported = sum(c.verdict == "supported" for c in claims)
    return FactCheck(
        round=round_no,
        passed=not bad,
        support_rate=round(supported / len(claims), 3) if claims else 1.0,
        claims=claims,
        revision_requests=[RevisionRequest(line_id=k, instruction="; ".join(v)) for k, v in requests.items()],
    )


def run(run_dir: Path, cfg: Config, llm: LLM) -> StepResult:
    run_dir = Path(run_dir)
    meter = Meter(llm)
    result = check(run_dir, cfg, llm)
    out = write_json(path(run_dir, "factcheck"), result)
    write_json(run_dir / "factcheck_rounds" / f"round_{result.round}.json", result)  # history for evaluation
    msg = (
        f"round {result.round}, support {result.support_rate}, {len(result.claims)} claims, "
        f"{len(result.revision_requests)} line(s) flagged"
    )
    return meter.result([out], run_dir, status="ok" if result.passed else "retry", message=msg)
