"""Show notes: a Markdown page with the episode title, the segments (with start times
when there is audio), the fact-check result and every source the script cites."""

from __future__ import annotations

from pathlib import Path

from symposium.agents.base import path
from symposium.schemas import (
    Brief,
    FactCheck,
    Note,
    Outline,
    ScriptLine,
    StepResult,
    Timings,
    read_json,
    read_jsonl,
)


def _clock(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m}:{s:02d}"


def build(run_dir: Path) -> str:
    run_dir = Path(run_dir)
    brief = read_json(path(run_dir, "brief"), Brief)
    outline = read_json(path(run_dir, "outline"), Outline)
    lines = read_jsonl(path(run_dir, "script"), ScriptLine)
    notes = {n.note_id: n for n in read_jsonl(path(run_dir, "notes"), Note)}
    check_path, timings_path = path(run_dir, "factcheck"), path(run_dir, "timings")
    check = read_json(check_path, FactCheck) if check_path.exists() else None
    timings = read_json(timings_path, Timings) if timings_path.exists() else None
    starts = {t.line_id: t.start_s for t in timings.lines} if timings else {}

    out = [f"# {outline.title}", "", outline.hook, ""]
    facts = [f"Topic: {brief.topic}"]
    if timings and timings.duration_s:
        facts.append(f"Length: {_clock(timings.duration_s)}")
    facts.append(
        f"Voices: {timings.voices['host']} (host), {timings.voices['expert']} (expert)" if timings else ""
    )
    out += [" · ".join(f for f in facts if f), "", "## In this episode", ""]
    for seg in outline.segments:
        first = next((x for x in lines if x.seg_id == seg.seg_id), None)
        at = f"**{_clock(starts[first.line_id])}** " if first and first.line_id in starts else ""
        out.append(f"- {at}**{seg.title}**. {seg.takeaway}")

    # Sources in the order the script first cites them, with how often each is cited.
    order: list[str] = []
    cited: dict[str, int] = {}
    titles: dict[str, str] = {}
    for line in lines:
        for nid in line.note_ids:
            n = notes.get(nid)
            if n is None:
                continue
            if n.source_url not in cited:
                order.append(n.source_url)
                cited[n.source_url] = 0
                titles[n.source_url] = n.source_title
            cited[n.source_url] += 1
    out += ["", "## Sources", ""]
    if order:
        for i, url in enumerate(order, 1):
            times = "cited once" if cited[url] == 1 else f"cited {cited[url]} times"
            out.append(f"{i}. [{titles[url]}]({url}) ({times})")
    else:
        out.append("No sources were cited.")
    researched = {n.source_url for n in notes.values()} - set(order)
    if researched:
        out += ["", f"The research also read {len(researched)} other source(s) not cited on air."]

    if check is not None:
        rate = f"{check.support_rate:.0%}"
        verdict = "passed" if check.passed else "did not fully pass"
        out += [
            "",
            "## Fact check",
            "",
            f"Every factual claim in the script was checked against the research notes. "
            f"After {check.round} round(s), {rate} of {len(check.claims)} claims are supported "
            f"by a source ({verdict}).",
        ]
    return "\n".join(out).rstrip() + "\n"


def run(run_dir: Path, cfg=None, llm=None) -> StepResult:
    target = path(run_dir, "show_notes")
    target.write_text(build(run_dir), encoding="utf-8")
    return StepResult(status="ok", outputs=[str(Path(target).relative_to(run_dir))], message="show notes")
