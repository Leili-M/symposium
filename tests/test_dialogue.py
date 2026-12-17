"""Host, Expert and Writer (Phase 3), offline with canned answers."""

import pytest

from symposium.agents.expert.agent import META_TALK
from symposium.agents.writer import agent as writer
from symposium.config import Config
from symposium.llm import LLM
from symposium.pipeline import run_partial
from symposium.schemas import DialogueTurn, Note, ScriptLine, read_jsonl
from symposium.tools.notes import NoteIndex


@pytest.fixture(scope="module")
def run_dir(tmp_path_factory):
    return run_partial(
        "Black holes", until="write", fake_llm=True, runs_dir=tmp_path_factory.mktemp("r"), log=lambda m: None
    )


def test_dialogue_alternates_and_closes_with_host(run_dir):
    turns = read_jsonl(run_dir / "dialogue_raw.jsonl", DialogueTurn)
    body = turns[:-1]
    assert all(a.speaker != b.speaker for a, b in zip(body, body[1:], strict=False))
    assert turns[0].speaker == "host" and turns[-1].speaker == "host"
    assert len({t.seg_id for t in turns}) == 4


def test_every_expert_line_has_sources(run_dir):
    lines = read_jsonl(run_dir / "script.jsonl", ScriptLine)
    notes = {n.note_id for n in read_jsonl(run_dir / "notes.jsonl", Note)}
    expert = [x for x in lines if x.speaker == "expert"]
    assert expert and all(x.note_ids and set(x.note_ids) <= notes for x in expert)
    assert all(not x.note_ids for x in lines if x.speaker == "host")


@pytest.mark.parametrize(
    "text",
    [
        "The provided notes do not cover that.",
        "According to the passages, yes.",
        "As note n012 says",
        "That is not detailed in our current notes.",
    ],
)
def test_meta_talk_is_detected(text):
    assert META_TALK.search(text)


def test_meta_talk_allows_normal_speech():
    assert not META_TALK.search("Honestly, nobody knows that yet. But here is what we do know.")


def test_fix_lines_restores_and_filters_ids():
    turns = [
        DialogueTurn(seg_id="s1", turn=1, speaker="host", text="How do black holes form?"),
        DialogueTurn(
            seg_id="s1",
            turn=2,
            speaker="expert",
            text="Massive stars collapse at the end of their lives.",
            note_ids=["n001"],
        ),
    ]
    lines = [
        writer.WLine(speaker="host", text="How do they form?", note_ids=["n001"]),
        writer.WLine(
            speaker="expert", text="When massive stars collapse at the end of their lives.", note_ids=[]
        ),
        writer.WLine(speaker="expert", text="Also a made-up claim.", note_ids=["n999"]),
    ]
    out = writer.fix_lines(lines, turns)
    assert out[0].note_ids == []
    assert out[1].note_ids == ["n001"]
    assert out[2].note_ids == []


def test_note_index_finds_relevant_note():
    llm = LLM(Config.load(fake_llm=True))
    notes = [
        Note(
            note_id=f"n00{i}",
            perspective="p",
            question="q",
            text=t,
            source_url="https://x",
            source_title="x",
            retrieved_at="2026-12-15T00:00:00Z",
        )
        for i, t in enumerate(
            [
                "Coffee was first brewed in Yemen.",
                "Black holes form when stars collapse.",
                "Tea is popular in China.",
            ],
            1,
        )
    ]
    assert NoteIndex(notes, llm).search("how do black holes form", k=1)[0].note_id == "n002"


def test_length_pass_runs_when_script_is_off_target(run_dir):
    # The canned script is far below 8 minutes, so the writer runs its length pass.
    from symposium.schemas import Manifest, read_json

    m = read_json(run_dir / "manifest.json", Manifest)
    assert "1 length pass" in m.step("write").message


def test_revise_uses_all_notes_and_cuts_repeat_host_lines():
    from symposium.schemas import Claim, FactCheck, RevisionRequest

    llm = LLM(Config.load(fake_llm=True))
    texts = ["Stars collapse into black holes.", "Hawking radiation slowly shrinks black holes."]
    notes = {
        f"n00{i}": Note(
            note_id=f"n00{i}",
            perspective="p",
            question="q",
            text=t,
            source_url="https://x",
            source_title="x",
            retrieved_at="2026-12-15T00:00:00Z",
        )
        for i, t in enumerate(texts, 1)
    }
    lines = [
        ScriptLine(line_id="L001", seg_id="s1", speaker="host", text="Do black holes last forever?"),
        ScriptLine(
            line_id="L002", seg_id="s1", speaker="expert", text="They live forever.", note_ids=["n001"]
        ),
        ScriptLine(line_id="L003", seg_id="s1", speaker="host", text="So they grow without end."),
    ]
    check = FactCheck(
        round=2,
        passed=False,
        support_rate=0.5,
        claims=[
            Claim(
                line_id="L002", claim="Black holes shrink through Hawking radiation", verdict="unsupported"
            ),
            Claim(line_id="L003", claim="Black holes grow without end", verdict="unsupported"),
        ],
        revision_requests=[
            RevisionRequest(line_id="L002", instruction="fix"),
            RevisionRequest(line_id="L003", instruction="fix"),
        ],
    )
    seen = []
    real_json = llm.json

    def spy(agent, prompt, **kw):
        seen.append(prompt)
        return real_json(agent, prompt, **kw)

    llm.json = spy
    out = writer.revise(lines, check, notes, llm)
    assert [x.line_id for x in out] == ["L001", "L002"]
    assert "n002" in seen[0]


def test_revise_keeps_host_questions_and_never_joins_expert_lines():
    from symposium.schemas import FactCheck, RevisionRequest

    llm = LLM(Config.load(fake_llm=True))

    def line(i, speaker, text):
        return ScriptLine(line_id=f"L00{i}", seg_id="s1", speaker=speaker, text=text)

    lines = [
        line(1, "expert", "Bias comes from training data."),
        line(2, "host", "So they are totally safe now. Are there hidden traps?"),
        line(3, "expert", "Yes, they can repeat stereotypes."),
        line(4, "host", "That is wild."),
        line(5, "expert", "And they can make things up."),
    ]
    reqs = [RevisionRequest(line_id=i, instruction="fix") for i in ("L002", "L004")]
    check = FactCheck(round=2, passed=False, support_rate=0.5, revision_requests=reqs)
    out = writer.revise(lines, check, {}, llm)
    assert [x.line_id for x in out] == ["L001", "L002", "L003", "L004", "L005"]
    assert out[1].text == "Are there hidden traps?"
    assert all(not (a.speaker == b.speaker == "expert") for a, b in zip(out, out[1:], strict=False))


def test_meta_talk_is_reworded_anywhere_in_the_script():
    llm = LLM(Config.load(fake_llm=True))
    lines = [
        ScriptLine(line_id="L001", seg_id="s1", speaker="host", text="How much do farmers earn?"),
        ScriptLine(
            line_id="L002",
            seg_id="s1",
            speaker="expert",
            text="We don't have data on income in these notes.",
            note_ids=["n001"],
        ),
    ]
    out, changed = writer.scrub_meta(lines, llm)
    assert changed == 1 and not META_TALK.search(out[1].text) and out[1].note_ids == ["n001"]


def test_host_reply_is_revisited_after_the_expert_line_changes():
    llm = LLM(Config.load(fake_llm=True))
    lines = [
        ScriptLine(line_id="L001", seg_id="s1", speaker="expert", text="Venice in 1640.", note_ids=["n1"]),
        ScriptLine(line_id="L002", seg_id="s1", speaker="host", text="Venice in 1645? So late!"),
    ]
    seen = []
    real = llm.json

    def spy(agent, prompt, **kw):
        seen.append(prompt)
        return real(agent, prompt, **kw)

    llm.json = spy
    writer._follow_up(lines, 0, "Venice in 1645.", llm)
    assert (
        seen and "Venice in 1645? So late!" in seen[0] and "Corrected expert line: Venice in 1640." in seen[0]
    )


def test_fix_delivery_drops_deliveries_that_do_not_fit():
    lines = [
        writer.WLine(speaker="host", text="So what is it?", delivery="interrupt"),
        writer.WLine(speaker="expert", text="It is a region of space where—"),
        writer.WLine(speaker="host", text="Mm-hm.", delivery="backchannel"),
        writer.WLine(speaker="host", text="Wait, nothing escapes?", delivery="interrupt"),
        writer.WLine(
            speaker="expert", text="This is far too long for a backchannel.", delivery="backchannel"
        ),
    ]
    out = writer.fix_delivery(lines)
    assert [x.delivery for x in out] == ["turn", "turn", "backchannel", "interrupt", "turn"]


def test_long_expert_lines_are_split_with_a_backchannel():
    long = " ".join(["Black holes form when massive stars collapse at the end of their lives."] * 6)
    lines = [
        writer.WLine(speaker="host", text="How do they form?"),
        writer.WLine(speaker="expert", text=long, note_ids=["n001"]),
    ]
    out = writer.split_long(lines)
    experts = [x for x in out if x.speaker == "expert"]
    assert len(experts) >= 2 and all(len(x.text.split()) <= writer.MAX_TURN_WORDS for x in experts)
    assert all(x.note_ids == ["n001"] for x in experts)
    assert out[2].delivery == "backchannel" and out[2].speaker == "host"
    assert " ".join(x.text for x in experts) == long
    assert writer.fix_delivery(out)[2].delivery == "backchannel"


def test_tidy_moves_dashes_and_joins_repeat_turns():
    lines = [
        writer.WLine(speaker="expert", text="Some say it escapes.", note_ids=["n1"]),
        writer.WLine(speaker="host", text="Or stays inside?", delivery="interrupt"),
        writer.WLine(speaker="expert", text="—while others say it stays.", note_ids=["n2"]),
        writer.WLine(speaker="expert", text="Nobody is sure.", note_ids=["n2", "n3"]),
        writer.WLine(speaker="host", text="Mm-hm.", delivery="backchannel"),
        writer.WLine(speaker="expert", text="It is open.", note_ids=["n3"]),
    ]
    out = writer.tidy(lines)
    assert out[2].text == "While others say it stays. Nobody is sure." and out[2].note_ids == ["n2", "n3"]
    assert [x.text for x in out[3:]] == ["Mm-hm.", "It is open."]  # a backchannel in between keeps them apart
    assert not writer.lively(out)  # no line is really cut off with a dash
    out[0].text = "Some say it—"
    out += [writer.WLine(speaker="host", text="Right.", delivery="backchannel")]
    assert not writer.lively(writer.fix_delivery(out))  # still reads like prose
    out[2].text = "Hmm... while others say it stays. Nobody is, uh, sure."
    out[4].text = "Well... it is open."
    assert writer.lively(writer.fix_delivery(out))


def test_a_line_cut_off_with_a_dash_is_interrupted_by_the_next_speaker():
    lines = [
        writer.WLine(speaker="host", text="So gravity just—"),
        writer.WLine(speaker="expert", text="Takes over completely."),
        writer.WLine(speaker="expert", text="...in the final stages of evap—"),
        writer.WLine(speaker="host", text="Right.", delivery="backchannel"),
        writer.WLine(speaker="expert", text="Another point."),
    ]
    out = writer.fix_delivery(lines)
    assert out[1].delivery == "interrupt"
    assert out[3].delivery == "interrupt"  # the listener cuts in when the same speaker carries on


def test_repeated_openers_are_taken_off_later_lines():
    def ln(i, speaker, text, delivery="turn"):
        return ScriptLine(line_id=f"L{i:03d}", seg_id="s1", speaker=speaker, text=text, delivery=delivery)

    lines = [
        ln(1, "expert", "Hmm... that's a good question. Nothing happens at the horizon."),
        ln(2, "host", "So wait, if that's true, then... what does it feel like?"),
        ln(3, "host", "Yeah, exactly.", "backchannel"),
        ln(4, "expert", "Hmm... that's a good question. The tides grow very strong."),
        ln(5, "host", "So wait, if that's true, then... is it ever safe to fall in?"),
        ln(6, "expert", "Yeah, exactly."),
    ]
    assert writer.vary_openers(lines) == 2
    assert lines[0].text.startswith("Hmm")
    assert lines[3].text == "The tides grow very strong."
    assert lines[4].text == "Is it ever safe to fall in?"
    assert lines[5].text == "Yeah, exactly."  # nothing would be left, so it stays


def test_repeats_are_cut_only_inside_an_expert_answer():
    llm = LLM(Config.load(fake_llm=True))
    llm.fake = False
    llm.json = lambda agent, prompt, **kw: writer.Repeats(drop=["L002", "L003", "L006"])

    def ln(i, speaker, text, delivery="turn"):
        return ScriptLine(line_id=f"L{i:03d}", seg_id="s1", speaker=speaker, text=text, delivery=delivery)

    lines = [
        ln(1, "host", "So how do black holes form?"),
        ln(2, "expert", "Big stars collapse at the end of their lives."),  # the only answer: kept
        ln(3, "host", "And then what?"),  # a host line: kept
        ln(4, "expert", "The core falls in on itself."),
        ln(5, "host", "Mm-hm.", "backchannel"),
        ln(6, "expert", "So yes, the core of a big star collapses."),  # repeats L004: cut, with L005
        ln(7, "host", "Wow."),
    ] + [ln(i, "host" if i % 2 else "expert", f"Line {i}.") for i in range(8, 30)]
    out, n = writer.drop_repeats(lines, llm)
    ids = [x.line_id for x in out]
    assert n == 1 and "L006" not in ids and "L005" not in ids
    assert {"L002", "L003", "L004"} <= set(ids)


def test_hesitations_are_added_when_too_few():
    lines = [
        ScriptLine(
            line_id=f"L{i:03d}",
            seg_id="s1",
            speaker="expert",
            text="Gravity, at that point, wins over every other force.",
        )
        for i in range(1, 11)
    ]
    added = writer.add_hesitations(lines)
    assert added == 4
    assert sum(bool(writer.SPONTANEOUS_RE.search(x.text)) for x in lines) == 4
    assert all(
        x.text.replace("uh, ", "")
        .replace("um, ", "")
        .replace("well, ", "")
        .replace("I mean, ", "")
        .replace("you know, ", "")
        == "Gravity, at that point, wins over every other force."
        for x in lines
    )


def test_hesitation_without_a_comma_goes_in_front():
    line = ScriptLine(
        line_id="L001", seg_id="s1", speaker="expert", text="Black holes bend light around them."
    )
    writer.add_hesitations([line], share=1.0)
    assert line.text.endswith(" Black holes bend light around them.")
    assert any(line.text.startswith(o + " ") for o in writer.OPENERS)


def test_a_short_host_reaction_before_the_host_opens_the_next_segment_goes():
    a = [writer.WLine(speaker="expert", text="Gravity wins."), writer.WLine(speaker="host", text="Got it.")]
    b = [
        writer.WLine(speaker="host", text="So how do we see them?"),
        writer.WLine(speaker="expert", text="By light."),
    ]
    out = writer.to_script([("s1", a), ("s2", b)])
    assert [x.text for x in out] == ["Gravity wins.", "So how do we see them?", "By light."]
