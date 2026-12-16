"""Expert: the guest who answers the host's questions from the sourced notes only.

The Expert has its own instructions and context: it sees the question, the last few turns,
and the notes that the note search (embeddings + reranker) finds for the question. It
answers in a spoken, friendly way, cites the note ids it used, and when the notes do not
cover a question it says so naturally, without mentioning notes or sources on air.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from symposium.agents.expert.prompts import SYSTEM
from symposium.llm import LLM
from symposium.schemas import Brief, DialogueTurn, Note, Segment
from symposium.tools.notes import NoteIndex

NOTES_PER_ANSWER = 6
META_TALK = re.compile(
    r"\b(provided|given|available|these|the|our|my|current|research)\s+(\w+\s+)?"
    r"(notes|passages|sources|documents|context)\b|\bnote n?\d{3}\b",
    re.IGNORECASE,
)


class Answer(BaseModel):
    text: str
    note_ids: list[str] = Field(default_factory=list)


def answer(
    question: str,
    seg: Segment,
    brief: Brief,
    history: list[DialogueTurn],
    index: NoteIndex,
    llm: LLM,
    words: int = 60,
) -> Answer:
    found = index.search(question, k=NOTES_PER_ANSWER, prefer=seg.note_ids)
    listing = "\n".join(f"{n.note_id}: {n.text}" for n in found)
    recent = "\n".join(f"{t.speaker.upper()}: {t.text}" for t in history[-4:]) or "(start of segment)"
    prompt = (
        f"Episode topic: {brief.topic} ({brief.audience} audience, {brief.style}).\n"
        f"Segment: {seg.title}. Goal: {seg.goal}\n"
        f"Recent conversation:\n{recent}\n\n"
        f"Research notes:\n{listing}\n\n"
        f"The host asks: {question}\n"
        f"Answer in about {words} words. "
        'JSON shape: {"text": str, "note_ids": [str]}'
    )
    fake_note = found[0] if found else None
    fake = {
        "text": fake_note.text[:300] if fake_note else "Honestly, that one is still an open question.",
        "note_ids": [fake_note.note_id] if fake_note else [],
    }
    ans = llm.json("expert", prompt, schema=Answer, system=SYSTEM, temperature=0.4, fake=fake)
    if META_TALK.search(ans.text):  # one retry if it talked about its notes on air
        ans = llm.json(
            "expert",
            prompt + "\nDo not mention notes, passages or sources in what you say.",
            schema=Answer,
            system=SYSTEM,
            temperature=0.4,
            fake=fake,
        )
    allowed = {n.note_id for n in found}
    ans.note_ids = [i for i in dict.fromkeys(ans.note_ids) if i in allowed]
    return ans


def run(*args, **kwargs):  # pragma: no cover - the dialogue step drives the expert
    raise RuntimeError("The Expert runs inside the dialogue step: see symposium.agents.host.agent.run")


__all__ = ["Answer", "Note", "answer"]
