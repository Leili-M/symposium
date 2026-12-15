"""Host: runs the conversation, turn by turn, with the Expert.

The Host speaks for a curious listener. For each outline segment it opens or bridges from
the last segment, asks a question, hears the Expert's answer, and then asks a follow-up
that reacts to what was said, until the segment's goal is covered. It closes the episode
with a short recap. The Host and the Expert are separate agents with separate instructions
and context; the Host sees the outline and short note summaries so that it asks questions
the research can answer.

This step writes dialogue_raw.jsonl (Host and Expert turns in speaking order).
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel

from symposium.agents import expert
from symposium.agents.base import Meter, path
from symposium.config import Config
from symposium.llm import LLM
from symposium.schemas import (
    Brief,
    DialogueTurn,
    Note,
    Outline,
    Segment,
    StepResult,
    read_json,
    read_jsonl,
    write_jsonl,
)
from symposium.tools.notes import NoteIndex

SYSTEM = (
    "You are the host of a two-person educational podcast called Symposium. You are curious, "
    "warm and a little playful, and you speak for a listener who is new to the topic. You ask "
    "one clear question at a time, react briefly to what the expert just said, and keep the "
    "conversation moving toward the segment's goal. Spoken English, short sentences, no lists "
    "or markdown. Do not state facts yourself, not even in the opening hook; let the expert explain. "
    "Never give the expert a name or title (say 'our expert'), and never claim the expert said "
    "something they did not say."
)


class HostTurn(BaseModel):
    text: str


def segment_budget(brief: Brief, cfg: Config) -> tuple[int, int]:
    """(questions per segment, expert words per answer) for the target length."""
    total = brief.target_minutes * cfg.audio.words_per_minute
    per_seg = total / max(brief.segments, 1)
    questions = cfg.dialogue.questions_per_segment
    answer_words = max(35, int((per_seg - questions * 25) / questions))
    return questions, answer_words


def host_line(
    kind: str,
    brief: Brief,
    outline: Outline,
    seg: Segment,
    notes_hint: str,
    history: list[DialogueTurn],
    llm: LLM,
    q_no: int,
    prev_seg: Segment | None,
) -> str:
    recent = "\n".join(f"{t.speaker.upper()}: {t.text}" for t in history[-4:]) or "(nothing yet)"
    task = {
        "open": (
            f"Open the episode: welcome listeners to Symposium, introduce today's topic "
            f"'{brief.topic}' with a question that sparks curiosity (inspired by: {outline.hook}; "
            "do not state it as a fact). Then ask the first question for "
            f"the segment '{seg.title}'. About 50 words."
        ),
        "bridge": (
            f"Briefly wrap up the segment '{prev_seg.title if prev_seg else ''}' in one sentence, "
            f"then move on to the segment '{seg.title}' and ask its first question. About 40 words."
        ),
        "follow": (
            "React in a few words to the expert's last answer, then ask the next question that "
            "moves toward the segment goal (a follow-up on something surprising is welcome). "
            "About 25 words."
        ),
        "close": (
            "Close the episode: thank our expert, recap in two or three sentences only ideas the "
            "expert actually explained in this conversation, and say goodbye to listeners. "
            "About 60 words."
        ),
    }[kind]
    prompt = (
        f"Episode: {outline.title}. Audience: {brief.audience}. Style: {brief.style}.\n"
        f"Current segment: {seg.title}. Goal: {seg.goal}. Takeaway: {seg.takeaway}\n"
        f"What the research covers for this segment:\n{notes_hint}\n\n"
        f"Recent conversation:\n{recent}\n\n"
        f"{task}\n"
        'JSON shape: {"text": str}'
    )
    opener = f"Welcome to Symposium! Today: {brief.topic}. " if kind == "open" else ""
    fake = {
        "open": f"{opener}{seg.title}: where do we start?",
        "bridge": f"Great. Now, {seg.title.lower()}: what should we know first?",
        "follow": f"Interesting! And what else about {seg.title.lower()}? (question {q_no})",
        "close": f"That's all for today on {brief.topic}. Thanks for listening to Symposium!",
    }[kind]
    return llm.json("host", prompt, schema=HostTurn, system=SYSTEM, temperature=0.7, fake={"text": fake}).text


def run(run_dir: Path, cfg: Config, llm: LLM) -> StepResult:
    run_dir = Path(run_dir)
    meter = Meter(llm)
    brief = read_json(path(run_dir, "brief"), Brief)
    outline = read_json(path(run_dir, "outline"), Outline)
    notes = read_jsonl(path(run_dir, "notes"), Note)
    index = NoteIndex(notes, llm)
    by_id = {n.note_id: n for n in notes}
    questions, answer_words = segment_budget(brief, cfg)

    turns: list[DialogueTurn] = []
    unknown = 0
    prev: Segment | None = None
    for s_i, seg in enumerate(outline.segments):
        hint = "\n".join(f"- {by_id[i].text[:160]}" for i in seg.note_ids if i in by_id)
        seg_turns: list[DialogueTurn] = []
        for q in range(questions):
            kind = "open" if (s_i == 0 and q == 0) else "bridge" if q == 0 else "follow"
            text = host_line(kind, brief, outline, seg, hint, turns + seg_turns, llm, q + 1, prev)
            seg_turns.append(
                DialogueTurn(seg_id=seg.seg_id, turn=len(seg_turns) + 1, speaker="host", text=text)
            )
            ans = expert.answer(text, seg, brief, turns + seg_turns, index, llm, words=answer_words)
            unknown += not ans.note_ids
            seg_turns.append(
                DialogueTurn(
                    seg_id=seg.seg_id,
                    turn=len(seg_turns) + 1,
                    speaker="expert",
                    text=ans.text,
                    note_ids=ans.note_ids,
                )
            )
        if s_i == len(outline.segments) - 1:
            text = host_line("close", brief, outline, seg, hint, turns + seg_turns, llm, 0, prev)
            seg_turns.append(
                DialogueTurn(seg_id=seg.seg_id, turn=len(seg_turns) + 1, speaker="host", text=text)
            )
        turns += seg_turns
        prev = seg

    out = write_jsonl(path(run_dir, "dialogue"), turns)
    words = sum(len(t.text.split()) for t in turns)
    msg = f"{len(turns)} turns, {words} words, {unknown} answer(s) without sources"
    return meter.result([out], run_dir, message=msg)
