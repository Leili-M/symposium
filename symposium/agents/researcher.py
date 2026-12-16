"""Researcher: STORM-style multi-perspective research.

1. Perspective discovery: read the tables of contents of related Wikipedia articles and
   ask the LLM for distinct perspectives on the topic.
2. Conversations, one per perspective and run concurrently: a writer with that perspective
   asks a question, the question becomes search queries, the best passages are picked with
   the reranker, and a grounded expert answers from them. The passages the expert used
   become notes (notes.jsonl), so every note is real source text with its URL.
3. Outline: segments with goals and the note ids each segment draws on (outline.json).
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, Field

from symposium.agents.base import Meter, path
from symposium.config import Config
from symposium.llm import LLM, overlap_score
from symposium.schemas import Brief, Note, Outline, StepResult, read_json, utcnow, write_json, write_jsonl
from symposium.tools.search import OfflineSearch, Page, Passage, SearchBackend, WebSearch, passages

PASSAGES_PER_TURN = 5
KEEP_PER_TURN = 3  # top reranked passages kept as notes even if the answer did not cite them
MIN_KEEP_SCORE = 0.1  # ...but only if the reranker finds them relevant to the question
PREFILTER = 40


class Perspective(BaseModel):
    name: str
    focus: str


class Perspectives(BaseModel):
    perspectives: list[Perspective] = Field(min_length=1)


class Question(BaseModel):
    question: str


class Queries(BaseModel):
    queries: list[str] = Field(min_length=1)


class RawSegment(BaseModel):
    seg_id: str = ""
    title: str
    goal: str = ""
    note_ids: list[str] = Field(default_factory=list)
    takeaway: str = ""


class RawOutline(BaseModel):
    """What the model returns; fix_outline() turns it into a valid Outline."""

    title: str
    hook: str = ""
    segments: list[RawSegment] = Field(min_length=1)


class Answer(BaseModel):
    answer: str
    used: list[int] = Field(default_factory=list)


def make_search(cfg: Config, topic: str, llm: LLM | None = None) -> SearchBackend:
    return OfflineSearch(topic) if cfg.fake_llm or getattr(llm, "fake", False) else WebSearch()


# 1. Perspectives -------------------------------------------------------------------------


def discover_perspectives(topic: str, search: SearchBackend, llm: LLM, n: int) -> list[Perspective]:
    hits = search.wiki_search(topic, limit=6)
    # Search also returns loosely related pages (e.g. an album named after the topic),
    # so keep the ones the reranker finds most relevant to the topic.
    scores = llm.rerank(topic, [f"{h.title}: {h.snippet}" for h in hits])
    hits = [h for _, h in sorted(zip(scores, hits, strict=True), key=lambda x: x[0], reverse=True)]
    tocs = []
    for h in hits[:3]:
        page = search.wiki_page(h.title)
        if page.toc:
            tocs.append(f"{page.title}: " + "; ".join(page.toc[:15]))
    basic = Perspective(name="basic fact writer", focus="the core facts a newcomer needs first")
    defaults = [
        Perspective(name="historian", focus="how understanding of the topic developed"),
        Perspective(name="practitioner", focus="how it is used or observed in practice"),
        Perspective(name="sceptic", focus="open questions, limits and common misconceptions"),
        Perspective(name="student", focus="intuitive explanations and examples"),
    ]
    prompt = (
        f"We are researching '{topic}' for an informative podcast. Related encyclopedia articles "
        f"and their sections:\n" + "\n".join(f"- {t}" for t in tocs) + "\n\n"
        f"Suggest {n - 1} distinct perspectives (kinds of people) whose questions together cover "
        "the topic well, each with a one-line focus. Do not repeat a basic overview perspective.\n"
        'JSON shape: {"perspectives": [{"name": str, "focus": str}]}'
    )
    found = llm.json(
        "researcher",
        prompt,
        schema=Perspectives,
        temperature=0.5,
        fake={"perspectives": [d.model_dump() for d in defaults[: n - 1]]},
    ).perspectives
    return [basic] + found[: max(n - 1, 0)]


# 2. Conversations ------------------------------------------------------------------------


def gather(queries: list[str], search: SearchBackend, use_arxiv: bool) -> list[Passage]:
    cands: list[Passage] = []
    seen_pages: set[str] = set()
    for q in queries[:2]:
        for hit in search.wiki_search(q, limit=3)[:2]:
            if hit.title in seen_pages:
                continue
            seen_pages.add(hit.title)
            cands += passages(search.wiki_page(hit.title))
    if use_arxiv and queries:
        pages: list[Page] = search.arxiv_search(queries[0], limit=2)
        for p in pages:
            cands += passages(p, min_chars=40)
    unique, seen = [], set()
    for c in cands:
        if c.text not in seen:
            seen.add(c.text)
            unique.append(c)
    return unique


def best_passages(question: str, cands: list[Passage], llm: LLM, k: int) -> list[tuple[float, Passage]]:
    """The k most relevant passages with their reranker scores, best first."""
    if not cands:
        return []
    pre = sorted(cands, key=lambda c: overlap_score(question, c.text), reverse=True)[:PREFILTER]
    scores = llm.rerank(question, [c.text for c in pre])
    return sorted(zip(scores, pre, strict=True), key=lambda x: x[0], reverse=True)[:k]


def converse(
    topic: str,
    brief: Brief,
    persp: Perspective,
    search: SearchBackend,
    llm: LLM,
    turns: int,
    use_arxiv: bool,
) -> list[tuple[str, Passage]]:
    history: list[tuple[str, str]] = []
    used_all: list[tuple[str, Passage]] = []
    for t in range(turns):
        past = "\n".join(f"Q: {q}\nA: {a}" for q, a in history) or "(none yet)"
        q = llm.json(
            "researcher",
            f"You are a {persp.name} preparing a podcast about '{topic}' for a {brief.audience} "
            f"audience. Your focus: {persp.focus}.\nConversation so far:\n{past}\n\n"
            "Ask one new, specific question that the conversation has not answered yet.\n"
            'JSON shape: {"question": str}',
            schema=Question,
            temperature=0.7,
            fake={"question": f"As a {persp.name}, what about {persp.focus} in {topic}? (turn {t + 1})"},
        ).question
        queries = llm.json(
            "researcher",
            f"Write 1 or 2 short search queries (a few words each) for an encyclopedia search that "
            f"would answer this question about '{topic}':\n{q}\n"
            'JSON shape: {"queries": [str]}',
            schema=Queries,
            fake={"queries": [f"{topic} {persp.focus}"]},
        ).queries
        scored = best_passages(q, gather(queries, search, use_arxiv), llm, PASSAGES_PER_TURN)
        top = [p for _, p in scored]
        if not top:
            history.append((q, "No sources found."))
            continue
        numbered = "\n".join(f"[{i}] ({p.title}) {p.text}" for i, p in enumerate(top))
        ans = llm.json(
            "researcher",
            "Answer the question in 2-4 sentences using only the passages below. List the "
            "numbers of the passages you used. If they do not answer it, say so and use none.\n"
            f"Question: {q}\nPassages:\n{numbered}\n"
            'JSON shape: {"answer": str, "used": [int]}',
            schema=Answer,
            fake={"answer": top[0].text[:200], "used": list(range(min(4, len(top))))},
        )
        # Like STORM's information table, the notes keep what the search found, not only
        # what one short answer cited: the cited passages plus the best few by reranker.
        cited = [i for i in dict.fromkeys(ans.used) if 0 <= i < len(top)]
        extra = [i for i in range(min(KEEP_PER_TURN, len(top))) if scored[i][0] >= MIN_KEEP_SCORE]
        keep = list(dict.fromkeys(cited + extra))
        used_all += [(q, top[i]) for i in keep]
        history.append((q, ans.answer))
    return used_all


# 3. Outline ------------------------------------------------------------------------------


def even_outline(brief: Brief, notes: list[Note]) -> dict:
    k = brief.segments
    size = max(1, len(notes) // k)
    segs = []
    for i in range(k):
        chunk = notes[i * size : (i + 1) * size] if i < k - 1 else notes[i * size :]
        segs.append(
            {
                "seg_id": f"s{i + 1}",
                "title": f"Part {i + 1}: {chunk[0].perspective if chunk else brief.topic}",
                "goal": f"Explain part {i + 1} of {brief.topic}.",
                "note_ids": [n.note_id for n in chunk],
                "takeaway": f"One clear idea from part {i + 1}.",
            }
        )
    return {"title": f"All about {brief.topic}", "hook": f"Why does {brief.topic} matter?", "segments": segs}


def fix_outline(
    outline: RawOutline, notes: list[Note], brief: Brief, llm: LLM, min_notes: int = 3
) -> Outline:
    """Drop unknown note ids, renumber segments, and give every segment at least
    `min_notes` notes by picking the most relevant ones."""
    ids = {n.note_id for n in notes}
    segs = outline.segments[: brief.segments]
    for i, seg in enumerate(segs, 1):
        seg.seg_id = f"s{i}"
        seg.note_ids = [x for x in dict.fromkeys(seg.note_ids) if x in ids]
        if len(seg.note_ids) < min_notes:
            scores = llm.rerank(f"{seg.title}. {seg.goal}", [n.text for n in notes])
            for _, n in sorted(zip(scores, notes, strict=True), key=lambda x: x[0], reverse=True):
                if len(seg.note_ids) >= min_notes:
                    break
                if n.note_id not in seg.note_ids:
                    seg.note_ids.append(n.note_id)
    return Outline.model_validate(
        {"title": outline.title, "hook": outline.hook, "segments": [s.model_dump() for s in segs]}
    )


def make_outline(brief: Brief, notes: list[Note], llm: LLM) -> Outline:
    listing = "\n".join(f"{n.note_id} [{n.perspective}] {n.source_title}: {n.text[:220]}" for n in notes)
    prompt = (
        f"Plan a {brief.target_minutes:g}-minute, {brief.segments}-segment podcast episode about "
        f"'{brief.topic}' for a {brief.audience} audience ({brief.style} style). Order the segments "
        "so each builds on the last. For each segment give a short title, the goal (what the "
        "listener learns), the ids of the notes it should use (4 to 6, only ids from the list; "
        "spread the notes so most of them are used), "
        "and a one-sentence takeaway. Also give a catchy episode title and a one-sentence hook.\n"
        f"Notes:\n{listing}\n"
        'JSON shape: {"title": str, "hook": str, "segments": [{"seg_id": "s1", "title": str, '
        '"goal": str, "note_ids": [str], "takeaway": str}]}'
    )
    outline = llm.json("outline", prompt, schema=RawOutline, fake=lambda: even_outline(brief, notes))
    return fix_outline(outline, notes, brief, llm)


# Agent entry point -----------------------------------------------------------------------


def research(brief: Brief, cfg: Config, llm: LLM, search: SearchBackend) -> list[Note]:
    n = max(1, cfg.research.perspectives)
    persps = discover_perspectives(brief.topic, search, llm, n)
    with ThreadPoolExecutor(max_workers=len(persps)) as pool:
        futures = [
            pool.submit(
                converse,
                brief.topic,
                brief,
                p,
                search,
                llm,
                cfg.research.turns_per_perspective,
                cfg.research.use_arxiv,
            )
            for p in persps
        ]
        results = [f.result() for f in futures]

    now = utcnow()
    notes: list[Note] = []
    seen: set[tuple[str, str]] = set()
    for persp, pairs in zip(persps, results, strict=True):
        for question, p in pairs:
            key = (p.url, p.text)
            if key in seen:
                continue
            seen.add(key)
            notes.append(
                Note(
                    note_id=f"n{len(notes) + 1:03d}",
                    perspective=persp.name,
                    question=question,
                    text=p.text,
                    source_url=p.url,
                    source_title=p.title,
                    retrieved_at=now,
                )
            )
    return notes


def run(run_dir: Path, cfg: Config, llm: LLM, *, search: SearchBackend | None = None) -> StepResult:
    run_dir = Path(run_dir)
    meter = Meter(llm)
    brief = read_json(path(run_dir, "brief"), Brief)
    notes = research(brief, cfg, llm, search or make_search(cfg, brief.topic, llm))
    if not notes:
        return meter.result([], run_dir, status="failed", message="no sources found")
    notes_out = write_jsonl(path(run_dir, "notes"), notes)
    outline = make_outline(brief, notes, llm)
    outline_out = write_json(path(run_dir, "outline"), outline)
    sources = len({n.source_url for n in notes})
    msg = f"{len(notes)} notes from {sources} sources, {len(outline.segments)} segments"
    return meter.result([notes_out, outline_out], run_dir, message=msg)


def run_extra(
    run_dir: Path, cfg: Config, llm: LLM, *, focus: str, search: SearchBackend | None = None
) -> StepResult:
    """One more research conversation on a gap the Fact-Checker found. New notes are
    appended to notes.jsonl; the outline stays as it is."""
    from symposium.schemas import read_jsonl

    run_dir = Path(run_dir)
    meter = Meter(llm)
    brief = read_json(path(run_dir, "brief"), Brief)
    notes = read_jsonl(path(run_dir, "notes"), Note)
    persp = Perspective(name="fact-checking researcher", focus=focus)
    pairs = converse(
        brief.topic,
        brief,
        persp,
        search or make_search(cfg, brief.topic, llm),
        llm,
        cfg.research.turns_per_perspective,
        cfg.research.use_arxiv,
    )
    seen = {(n.source_url, n.text) for n in notes}
    now = utcnow()
    added = 0
    for question, p in pairs:
        if (p.url, p.text) in seen:
            continue
        seen.add((p.url, p.text))
        notes.append(
            Note(
                note_id=f"n{len(notes) + 1:03d}",
                perspective=persp.name,
                question=question,
                text=p.text,
                source_url=p.url,
                source_title=p.title,
                retrieved_at=now,
            )
        )
        added += 1
    out = write_jsonl(path(run_dir, "notes"), notes)
    return meter.result([out], run_dir, message=f"{added} new notes on '{focus}'")
