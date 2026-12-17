"""Writer: turns the raw dialogue into the final spoken script, and revises lines the
Fact-Checker flags.

Script mode, one LLM call per segment: smooth the wording into natural speech, split long
answers, add short reactions, interruptions and listener backchannels ("mm-hm"), pick a
style per line, and keep every factual expert line tied to its note ids. Facts may come
only from the expert's raw turns. If the episode ends up outside the target length, one
more pass per segment lengthens or shortens it.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, Field

from symposium.agents.base import Meter, path
from symposium.agents.expert.agent import META_TALK
from symposium.agents.writer.prompts import DELIVERY_HELP, SPONTANEOUS, SYSTEM
from symposium.config import Config
from symposium.llm import LLM, overlap_score
from symposium.schemas import (
    STYLES,
    Brief,
    Delivery,
    DialogueTurn,
    FactCheck,
    Note,
    ScriptLine,
    Speaker,
    StepResult,
    Style,
    read_json,
    read_jsonl,
    write_jsonl,
)

PAUSE_MS = {
    "neutral": 300,
    "curious": 250,
    "excited": 250,
    "surprised": 400,
    "thoughtful": 500,
    "laughing": 350,
    "serious": 450,
}
SEGMENT_PAUSE_MS = 900
TOLERANCE = 0.08  # aim close: cutting repeats and revisions later shorten the script
LENGTH_HEADROOM = 1.06  # write a little long for the same reason


MAX_BACKCHANNEL_WORDS = 4
MAX_TURN_WORDS = 32  # a longer expert line is split, with a listener backchannel between
BACKCHANNELS = ["Mm-hm.", "Right.", "Yeah.", "Okay.", "Huh.", "Mm.", "Sure."]


class WLine(BaseModel):
    speaker: Speaker
    text: str
    style: Style = "neutral"
    note_ids: list[str] = Field(default_factory=list)
    delivery: Delivery = "turn"


class WSegment(BaseModel):
    lines: list[WLine] = Field(min_length=1)


class Revision(BaseModel):
    text: str
    note_ids: list[str]


def words(lines) -> int:
    return sum(len(x.text.split()) for x in lines)


def guess_style(turn: DialogueTurn) -> str:
    if turn.speaker == "host":
        return "curious" if turn.text.rstrip().endswith("?") else "excited"
    return "thoughtful" if turn.note_ids else "neutral"


def as_wlines(turns: list[DialogueTurn]) -> list[dict]:
    return [
        {"speaker": t.speaker, "text": t.text, "style": guess_style(t), "note_ids": t.note_ids} for t in turns
    ]


def write_segment(
    turns: list[DialogueTurn],
    brief: Brief,
    target_words: int,
    llm: LLM,
    current: list[WLine] | None = None,
    last: bool = False,
) -> list[WLine]:
    raw = "\n".join(
        f"{t.speaker.upper()}{(' ' + str(t.note_ids)) if t.note_ids else ''}: {t.text}" for t in turns
    )
    if current is None:
        task = (
            f"Rewrite this raw conversation as the final script for one segment, about {target_words} "
            "words in total. Keep the order of ideas."
        )
        if last:
            task += (
                " This is the last segment of the episode: after the last point, close with one short "
                "line from the host thanking the expert and saying goodbye to the listeners, and a "
                "short reply from the expert. The closing adds no facts and does not sum up."
            )
        fake = {"lines": as_wlines(turns)}
    else:
        now = words(current)
        draft = "\n".join(f"{x.speaker.upper()} {x.note_ids}: {x.text}" for x in current)
        change = "Lengthen" if now < target_words else "Shorten"
        task = (
            f"{change} this segment script from {now} to about {target_words} words. When lengthening, "
            "let the expert unpack the raw turns with more explanation and examples, and add host "
            "reactions or follow-ups; never add facts that are not in the raw turns.\n"
            f"Current script:\n{draft}"
        )
        fake = {"lines": [x.model_dump() for x in current]}
    prompt = (
        f"Topic: {brief.topic} ({brief.audience} audience, {brief.style} style).\n"
        f"Raw conversation (expert turns show their note ids):\n{raw}\n\n{task}\n"
        f"Styles: {', '.join(STYLES)}. Give each expert line that states a fact the note ids it "
        f"relies on.\n{SPONTANEOUS}\n{DELIVERY_HELP}\n"
        'JSON shape: {"lines": [{"speaker": "host"|"expert", "text": str, "style": str, '
        '"note_ids": [str], "delivery": "turn"|"interrupt"|"backchannel"}]}'
    )
    seg = llm.json("writer", prompt, schema=WSegment, system=SYSTEM, temperature=0.5, fake=fake)
    lines = fix_delivery(tidy(fix_lines(seg.lines, turns)))
    if not llm.fake and not lively(lines):
        again = (
            prompt + "\nYour last version read like turns being read out. Rewrite it so it sounds like a "
            "real conversation: at least two backchannels, at least one interruption (the line "
            "before it stops mid-sentence with '—'), no two full turns in a row by one speaker, "
            "pauses and hesitations ('...', 'uh', 'hmm, good question') in a few lines, and no "
            "line over 40 words.\n"
            "Last version:\n" + "\n".join(f"{x.speaker.upper()} [{x.delivery}]: {x.text}" for x in lines)
        )
        seg = llm.json("writer", again, schema=WSegment, system=SYSTEM, temperature=0.6, fake=fake)
        retry = fix_delivery(tidy(fix_lines(seg.lines, turns)))
        if lively(retry) or score(retry) > score(lines):
            lines = retry
    return split_long(lines)


def score(lines: list[WLine]) -> int:
    return sum(x.delivery != "turn" for x in lines)


def lively(lines: list[WLine]) -> bool:
    """At least two backchannels, one interruption that really cuts a line off, and a
    hesitation or pause in at least a third of the lines."""
    backs = sum(x.delivery == "backchannel" for x in lines)
    main = [x for x in lines if x.delivery != "backchannel"]
    cuts = sum(
        b.delivery == "interrupt" and a.text.rstrip().endswith(DASHES)
        for a, b in zip(main, main[1:], strict=False)
    )
    loose = sum(bool(SPONTANEOUS_RE.search(x.text)) for x in main)
    return backs >= 2 and cuts >= 1 and loose >= max(2, len(main) // 3)


SPONTANEOUS_RE = re.compile(r"\.\.\.|…|\b(uh|um|hmm|well|I mean|you know)\b", re.IGNORECASE)
DASHES = ("—", "–", "--", "-")


def tidy(lines: list[WLine]) -> list[WLine]:
    """Mechanical fixes after the model: a line never starts with a dash (that belongs at the
    end of the line that was cut off), and two full turns in a row by the same speaker are
    joined into one line (split_long may split it again with a backchannel)."""
    out: list[WLine] = []
    for line in lines:
        text = line.text.lstrip("—–- ").strip()
        if text != line.text.strip() and text:
            line.text = text[0].upper() + text[1:]
        prev = next((x for x in reversed(out) if x.delivery != "backchannel"), None)
        if prev is not None and out[-1] is prev and prev.speaker == line.speaker and line.delivery == "turn":
            prev.text = f"{prev.text.rstrip()} {line.text}"
            prev.note_ids = list(dict.fromkeys(prev.note_ids + line.note_ids))
            continue
        out.append(line)
    return out


def split_long(lines: list[WLine]) -> list[WLine]:
    """Split an expert line over MAX_TURN_WORDS at sentence boundaries into pieces of about
    equal length and put a short listener backchannel between them, so nobody talks for
    half a minute without a sound from the other side. Every piece keeps the line's note ids."""
    out: list[WLine] = []
    for line in lines:
        total = len(line.text.split())
        sents = _sentences(line.text)
        if line.speaker != "expert" or total <= MAX_TURN_WORDS or len(sents) < 2:
            out.append(line)
            continue
        target = total / -(-total // MAX_TURN_WORDS)
        pieces: list[list[str]] = [[]]
        size = 0
        for sent in sents:
            n = len(sent.split())
            if pieces[-1] and (size >= target or size + n > MAX_TURN_WORDS):
                pieces.append([])
                size = 0
            pieces[-1].append(sent)
            size += n
        for k, piece in enumerate(pieces):
            if k:
                reaction = BACKCHANNELS[(len(out)) % len(BACKCHANNELS)]
                out.append(WLine(speaker="host", text=reaction, style="neutral", delivery="backchannel"))
            update = {"text": " ".join(piece)} | ({"delivery": "turn"} if k else {})
            out.append(line.model_copy(update=update))
    return out


def fix_lines(lines: list[WLine], turns: list[DialogueTurn]) -> list[WLine]:
    """Keep only note ids that the segment's raw turns used, and give an expert line that
    lost its ids the ids of the raw expert turn it is closest to."""
    expert_turns = [t for t in turns if t.speaker == "expert"]
    allowed = {i for t in expert_turns for i in t.note_ids}
    out = []
    for line in lines:
        text = line.text.strip()
        if not text or META_TALK.search(text) and line.speaker == "host":
            continue
        line.text = text
        line.note_ids = [i for i in dict.fromkeys(line.note_ids) if i in allowed]
        if line.speaker == "expert" and not line.note_ids and expert_turns:
            best = max(expert_turns, key=lambda t: overlap_score(text, t.text))
            if overlap_score(text, best.text) >= 0.3:
                line.note_ids = list(best.note_ids)
        if line.speaker == "host" or line.delivery == "backchannel":
            line.note_ids = []
        out.append(line)
    return out


def fix_delivery(lines: list) -> list:
    """Make deliveries match the words. A backchannel is a few words from the speaker who
    is listening; an interruption cuts into the other speaker's line; a segment's first line
    is a normal turn. A line that stops on a dash is cut off by whoever speaks next: that
    line becomes an interruption, or, if the same speaker carries on, the backchannel in
    between becomes the interruption. Works on WLine and ScriptLine."""
    main = None  # the last line that is not a backchannel
    for i, line in enumerate(lines):
        other = main is not None and main.speaker != line.speaker
        if line.delivery == "backchannel":
            if not (other and len(line.text.split()) <= MAX_BACKCHANNEL_WORDS and not line.note_ids):
                line.delivery = "turn"
        elif line.delivery == "interrupt" and not other:
            line.delivery = "turn"
        elif line.delivery == "turn" and other and main.text.rstrip().endswith(DASHES):
            line.delivery = "interrupt"
        if line.delivery != "backchannel":
            if main is not None and main.text.rstrip().endswith(DASHES) and not other:
                between = [x for x in lines[lines.index(main) + 1 : i] if x.delivery == "backchannel"]
                if between:
                    between[0].delivery = "interrupt"
            main = line
    return lines


def jitter_ms(key: str, spread: int = 120) -> int:
    """A small, repeatable change to a pause, so turn-taking does not sound metronomic."""
    import zlib

    return zlib.crc32(key.encode()) % (2 * spread + 1) - spread


def to_script(segments: list[tuple[str, list[WLine]]]) -> list[ScriptLine]:
    lines: list[ScriptLine] = []
    for s_i, (_, seg_lines) in enumerate(segments[1:], 1):
        # a short host reaction that ends a segment, right before the host opens the next, goes
        prev = segments[s_i - 1][1]
        if (
            len(prev) > 1
            and seg_lines
            and prev[-1].speaker == "host" == seg_lines[0].speaker
            and "?" not in prev[-1].text
            and len(prev[-1].text.split()) <= 6
        ):
            prev.pop()
    for s_i, (seg_id, seg_lines) in enumerate(segments):
        fix_delivery(seg_lines)
        for l_i, w in enumerate(seg_lines):
            last_in_seg = l_i == len(seg_lines) - 1 and s_i < len(segments) - 1
            line_id = f"L{len(lines) + 1:03d}"
            pause = PAUSE_MS.get(w.style, 300) + jitter_ms(line_id)
            lines.append(
                ScriptLine(
                    line_id=line_id,
                    seg_id=seg_id,
                    speaker=w.speaker,
                    text=w.text,
                    style=w.style,
                    pause_after_ms=SEGMENT_PAUSE_MS if last_in_seg else max(120, pause),
                    note_ids=w.note_ids,
                    delivery=w.delivery,
                )
            )
    return lines


def write_script(
    brief: Brief, turns: list[DialogueTurn], cfg: Config, llm: LLM
) -> tuple[list[ScriptLine], str]:
    target = int(brief.target_minutes * cfg.audio.words_per_minute)
    seg_ids = list(dict.fromkeys(t.seg_id for t in turns))
    by_seg = {s: [t for t in turns if t.seg_id == s] for s in seg_ids}
    target = int(target * LENGTH_HEADROOM)
    per_seg = max(60, target // max(len(seg_ids), 1))
    with ThreadPoolExecutor(max_workers=max(1, len(seg_ids))) as pool:  # segments are independent
        segs = list(
            zip(
                seg_ids,
                pool.map(
                    lambda s: write_segment(by_seg[s], brief, per_seg, llm, last=s == seg_ids[-1]), seg_ids
                ),
                strict=True,
            )
        )

    total = sum(words(x) for _, x in segs)
    passes = 0
    if abs(total - target) > TOLERANCE * target:
        passes = 1
        with ThreadPoolExecutor(max_workers=max(1, len(segs))) as pool:
            redo = pool.map(
                lambda sx: write_segment(
                    by_seg[sx[0]], brief, per_seg, llm, current=sx[1], last=sx[0] == seg_ids[-1]
                ),
                segs,
            )
            segs = list(zip(seg_ids, redo, strict=True))
        total = sum(words(x) for _, x in segs)
    minutes = total / cfg.audio.words_per_minute
    lines, scrubbed = scrub_meta(to_script(segs), llm)
    lines, dropped = drop_repeats(lines, llm)
    varied = vary_openers(lines)
    hesitant = add_hesitations(lines)
    msg = f"{total} words (~{minutes:.1f} min, target {brief.target_minutes:g}), {passes} length pass(es)"
    n_int = sum(x.delivery == "interrupt" for x in lines)
    n_back = sum(x.delivery == "backchannel" for x in lines)
    msg += f", {n_int} interruption(s), {n_back} backchannel(s)"
    if scrubbed:
        msg += f", {scrubbed} line(s) reworded to drop talk about notes"
    if dropped or varied:
        msg += f", {dropped} repeated line(s) cut, {varied} repeated opener(s) removed"
    if hesitant:
        msg += f", {hesitant} hesitation(s) added"
    return lines, msg


def scrub_meta(lines: list[ScriptLine], llm: LLM) -> tuple[list[ScriptLine], int]:
    """Reword any line that talks about the notes or sources on air ("in these notes"),
    keeping its meaning and its note ids. Returns the lines and how many were changed."""
    changed = 0
    for line in lines:
        if not META_TALK.search(line.text):
            continue
        prompt = (
            "This podcast line mentions the research notes or sources, which listeners cannot "
            "see. Say the same thing naturally without mentioning notes, sources or documents. "
            "If it says something is not covered, say it goes beyond today's episode. Keep the "
            "length and tone.\n"
            f"Line ({line.speaker}): {line.text}\n"
            'JSON shape: {"text": str, "note_ids": [str]}'
        )
        fake = {"text": META_TALK.sub("what we know", line.text), "note_ids": line.note_ids}
        rev = llm.json("writer", prompt, schema=Revision, system=SYSTEM, fake=fake)
        if rev.text.strip() and not META_TALK.search(rev.text):
            line.text = rev.text.strip()
            changed += 1
    return lines, changed


def _follow_up(lines: list[ScriptLine], i: int, old: str, llm: LLM) -> None:
    """After expert line I changed, make the host's reply that follows it still fit."""
    nxt = lines[i + 1] if i + 1 < len(lines) else None
    if nxt is None or nxt.speaker != "host" or nxt.seg_id != lines[i].seg_id or nxt.delivery == "backchannel":
        return
    host = lines[i + 1]
    prompt = (
        "In a podcast, the expert's line was corrected. The host's reply that follows may "
        "now repeat something the expert no longer says (a date, a name, a number). Rewrite "
        "the host's reply so it fits the corrected line; it must not state new facts. If it "
        "already fits, return it unchanged.\n"
        f"Old expert line: {old}\nCorrected expert line: {lines[i].text}\n"
        f"Host reply: {host.text}\n"
        'JSON shape: {"text": str, "note_ids": []}'
    )
    rev = llm.json("writer", prompt, schema=Revision, system=SYSTEM, fake={"text": host.text, "note_ids": []})
    if rev.text.strip() and not META_TALK.search(rev.text):
        host.text = rev.text.strip()


class Repeats(BaseModel):
    drop: list[str] = Field(default_factory=list)


MAX_DROP_SHARE = 0.1  # never cut more than this share of an episode's lines as repeats


def drop_repeats(lines: list[ScriptLine], llm: LLM) -> tuple[list[ScriptLine], int]:
    """Segments are written in parallel and revisions are made line by line, so a point can
    come back later in the episode. One call over the whole script names the lines that
    only repeat an earlier line; they are cut (nothing is reworded, so no fact changes).
    A host question that an answer follows is never cut. Returns the lines and the count."""
    if llm.fake or len(lines) < 4:
        return lines, 0
    listing = "\n".join(f"{x.line_id} {x.speaker.upper()}: {x.text}" for x in lines)
    prompt = (
        "Here is a podcast script. List the ids of EXPERT lines that only repeat or rephrase a "
        "point an earlier line already made, or that only say a point goes beyond today's "
        "episode. Keep the first time a point is made. Never list a line that is the only "
        "answer to a host question, a host line, or the closing goodbye. If nothing repeats, "
        "return an empty list.\n"
        f"{listing}\n"
        'JSON shape: {"drop": [str]}'
    )
    found = llm.json("writer", prompt, schema=Repeats, system=SYSTEM, fake={"drop": []})
    pos = {x.line_id: i for i, x in enumerate(lines)}
    drop: set[str] = set()
    for line_id in found.drop:
        i = pos.get(line_id)
        if i is None or len(drop) >= MAX_DROP_SHARE * len(lines) or lines[i].speaker != "expert":
            continue
        # Only a piece that continues an expert answer may go: the piece before it (skipping
        # backchannels and lines already cut) must be the expert's too, so every host
        # question keeps an answer and no host turns are left side by side.
        k = i - 1
        while k >= 0 and (lines[k].delivery == "backchannel" or lines[k].line_id in drop):
            k -= 1
        if k < 0 or lines[k].speaker != "expert" or lines[k].seg_id != lines[i].seg_id:
            continue
        drop.add(line_id)
        if lines[i - 1].delivery == "backchannel":  # the listener's "mm-hm" went with it
            drop.add(lines[i - 1].line_id)
    kept = [x for x in lines if x.line_id not in drop]
    for seg in dict.fromkeys(x.seg_id for x in kept):  # a cut line can strand an interruption
        fix_delivery([x for x in kept if x.seg_id == seg])
    return kept, sum(x.speaker == "expert" for x in lines if x.line_id in drop)


MAX_OPENER_WORDS = 7


def _norm(text: str) -> str:
    return re.sub(r"[^a-z ]", "", text.lower()).strip()


def vary_openers(lines: list) -> int:
    """A stock opener ("Hmm... that's a good question.", "So wait, if that's true,
    then...") sounds scripted the second time. Segments are written apart, so the same
    opener can turn up in several. Keep the first one and take it off later lines (the
    rest of the line stays). Returns how many were removed."""
    seen: set[str] = set()
    removed = 0
    for line in lines:
        if line.delivery == "backchannel":
            continue
        text = line.text.strip()
        opener = ""
        first = re.match(r"^(.+?(?<!\.)[.!?](?!\.))\s+(?=\S)", text)
        pause = re.match(r"^(.{2,60}?(?:\.\.\.|…))\s*(?=\S)", text)
        if first and len(first.group(1).split()) <= MAX_OPENER_WORDS - 1:
            opener = first.group(1)
        elif pause and len(pause.group(1).split()) <= MAX_OPENER_WORDS:
            opener = pause.group(1)
        key = _norm(opener)
        if not key or len(key.split()) < 2:
            continue
        if key in seen:
            rest = text[len(opener) :].lstrip(" ,")
            if len(rest.split()) >= 3:
                line.text = rest[0].upper() + rest[1:]
                removed += 1
            continue
        seen.add(key)
    return removed


HESITATIONS = ["uh,", "um,", "well,", "I mean,", "you know,"]
OPENERS = ["So...", "Well,", "Um, so", "Hmm,", "Uh, well,", "I mean,"]


def add_hesitations(lines: list, share: float = 0.4) -> int:
    """Make sure enough expert lines sound thought out loud. If fewer than SHARE of them
    hold a pause or filler, a filler goes after the first comma of a few more (or a '...'
    after the first few words), picked by line id so the result repeats. No word of the
    line changes, so no fact changes. Returns how many were added."""
    experts = [x for x in lines if x.speaker == "expert" and x.delivery != "backchannel"]
    have = sum(bool(SPONTANEOUS_RE.search(x.text)) for x in experts)
    need = int(share * len(experts)) - have
    added = 0
    plain = [x for x in experts if not SPONTANEOUS_RE.search(x.text)]
    for n, line in enumerate(plain):
        if added >= need:
            break
        if n % 2:  # spread them out: every other plain line at most
            continue
        filler = HESITATIONS[zlib_hash(line.line_id) % len(HESITATIONS)]
        head, comma, tail = line.text.partition(", ")
        if comma and len(head.split()) <= 8:
            line.text = f"{head}, {filler} {tail}"
        else:
            opener = OPENERS[zlib_hash(line.line_id) % len(OPENERS)]
            line.text = f"{opener} {line.text}"  # case kept: the first word may be a name
        added += 1
    return added


def zlib_hash(key: str) -> int:
    import zlib

    return zlib.crc32(key.encode())


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s.strip()]


def revise(lines: list[ScriptLine], check: FactCheck, notes: dict[str, Note], llm: LLM) -> list[ScriptLine]:
    """Rewrite only the flagged lines. Each rewrite sees the notes the line cites, the
    Fact-Checker's best notes, and a fresh search over all notes (so notes from extra
    research reach the Writer). A host line flagged again after a revision is cut."""
    from symposium.tools.notes import NoteIndex

    index = NoteIndex(list(notes.values()), llm)
    by_id = {line.line_id: line for line in lines}
    pos = {line.line_id: i for i, line in enumerate(lines)}
    drop: set[str] = set()
    for req in check.revision_requests:
        line = by_id.get(req.line_id)
        if line is None:
            continue
        flagged = [c for c in check.claims if c.line_id == req.line_id]
        if line.speaker == "host" and check.round >= 2:
            # The host states no facts, so after a second failure keep only its questions.
            # A line with no question is cut, unless that would put two expert lines together.
            questions = [s for s in _sentences(line.text) if s.endswith("?")]
            if questions:
                line.text = " ".join(questions)
                line.note_ids = []
                continue
            i = pos[req.line_id]
            prev_expert = i > 0 and lines[i - 1].speaker == "expert"
            next_expert = i + 1 < len(lines) and lines[i + 1].speaker == "expert"
            if not (prev_expert and next_expert):
                drop.add(line.line_id)
                continue
        relevant = [notes[i] for i in line.note_ids if i in notes]
        relevant += [notes[c.best_note_id] for c in flagged if c.best_note_id in notes]
        for c in flagged:
            relevant += index.search(c.claim, k=3)
        uniq = {n.note_id: n for n in relevant}
        notes_text = "\n".join(f"{n.note_id}: {n.text}" for n in uniq.values()) or "(none)"
        best = next((notes[c.best_note_id] for c in flagged if c.best_note_id in notes), None)
        fake = {
            "text": best.text if best else line.text,
            "note_ids": [best.note_id] if best else line.note_ids,
        }
        i = pos[req.line_id]
        before = lines[i - 1] if i > 0 else None
        context = (
            f"It answers this line ({before.speaker}): {before.text}\nThe new line must still answer it "
            "with what the notes support. If they cover only part of it, answer that part and leave "
            "the rest out without saying it is left out (do not claim that nobody knows).\n"
            if before is not None and before.speaker != line.speaker
            else ""
        )
        after = [
            x.text for x in lines[i + 1 : i + 5] if x.seg_id == line.seg_id and x.delivery != "backchannel"
        ]
        if after:
            context += "These lines come next, so do not make their points here:\n" + "\n".join(after) + "\n"
        limit = max(len(line.text.split()) + 5, 20)
        prompt = (
            "Rewrite this podcast line so that every fact is supported by the notes: fix a claim "
            "the notes state differently, and drop a claim no note supports. "
            + (
                "This is the HOST, who states no facts: turn the claim into a question or a short reaction. "
                if line.speaker == "host"
                else ""
            )
            + f"Keep the speaker's tone, use at most {limit} words, and never mention notes or sources "
            "on air. Return the ids of the notes that support the new line.\n"
            f"{context}Line ({line.speaker}): {line.text}\n"
            f"Fact-checker: {req.instruction}\nNotes:\n{notes_text}\n"
            'JSON shape: {"text": str, "note_ids": [str]}'
        )
        rev = llm.json("writer", prompt, schema=Revision, system=SYSTEM, fake=fake)
        if META_TALK.search(rev.text):
            rev = llm.json(
                "writer",
                prompt + "\nYour last version mentioned notes or sources on air; remove that.",
                schema=Revision,
                system=SYSTEM,
                fake=fake,
            )
        before_text = line.text
        line.text = rev.text.strip() or line.text
        asked = [x for x in _sentences(before_text) if x.endswith("?")]
        if line.speaker == "host" and asked and "?" not in line.text:  # the question must stay
            line.text = f"{line.text} {asked[-1]}".strip()
        line.note_ids = [] if line.speaker == "host" else [i for i in rev.note_ids if i in notes]
        if line.speaker == "expert" and line.text != before_text:
            _follow_up(lines, pos[req.line_id], before_text, llm)
    lines, _ = scrub_meta(lines, llm)
    kept = [x for x in lines if x.line_id not in drop]
    vary_openers(kept)
    add_hesitations(kept)
    return kept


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
    brief = read_json(path(run_dir, "brief"), Brief)
    turns = read_jsonl(path(run_dir, "dialogue"), DialogueTurn)
    lines, msg = write_script(brief, turns, cfg, llm)
    out = write_jsonl(script_path, lines)
    return meter.result([out], run_dir, message=msg)
