"""The walking skeleton: an offline run produces all contract files and audio."""

import pytest

from symposium import schemas as S
from symposium.pipeline import make_episode, status


@pytest.fixture(scope="module")
def run_dir(tmp_path_factory):
    return make_episode(
        "Black holes", fake_llm=True, runs_dir=tmp_path_factory.mktemp("runs"), log=lambda m: None
    )


def test_all_contract_files_exist_and_validate(run_dir):
    S.read_json(run_dir / "brief.json", S.Brief)
    notes = S.read_jsonl(run_dir / "notes.jsonl", S.Note)
    outline = S.read_json(run_dir / "outline.json", S.Outline)
    turns = S.read_jsonl(run_dir / "dialogue_raw.jsonl", S.DialogueTurn)
    lines = S.read_jsonl(run_dir / "script.jsonl", S.ScriptLine)
    S.read_json(run_dir / "factcheck.json", S.FactCheck)
    timings = S.read_json(run_dir / "audio" / "timings.json", S.Timings)
    S.read_json(run_dir / "manifest.json", S.Manifest)

    note_ids = {n.note_id for n in notes}
    assert all(set(s.note_ids) <= note_ids for s in outline.segments)
    assert {t.speaker for t in turns} == {"host", "expert"}
    assert [t.line_id for t in timings.lines] == [line.line_id for line in lines]


def test_review_loop_rejects_then_passes(run_dir):
    m = status(run_dir)
    names = [s.name for s in m.steps]
    assert names == [
        "brief",
        "research",
        "dialogue",
        "write",
        "factcheck_1",
        "revise_1",
        "factcheck_2",
        "voice",
        "show_notes",
    ]
    assert m.step("factcheck_1").status == "retry"
    check = S.read_json(run_dir / "factcheck.json", S.FactCheck)
    assert check.round == 2 and check.passed


def test_manifest_and_audio(run_dir):
    m = status(run_dir)
    assert m.status == "ok" and m.fake_llm and m.llm_calls > 0
    assert (run_dir / "audio" / "episode.mp3").exists() or (run_dir / "audio" / "episode.wav").exists()


def test_run_folders_do_not_collide(tmp_path):
    a = make_episode("Same topic", fake_llm=True, runs_dir=tmp_path, log=lambda m: None)
    b = make_episode("Same topic", fake_llm=True, runs_dir=tmp_path, log=lambda m: None)
    assert a != b and a.parent == b.parent


@pytest.mark.parametrize("agent", ["researcher", "host", "writer", "factchecker", "voice"])
def test_one_agent_can_be_rerun_on_a_copy(run_dir, agent):
    from symposium.pipeline import rerun_agent

    before = (run_dir / "script.jsonl").read_text(encoding="utf-8")
    target = rerun_agent(agent, run_dir, fake_llm=True, log=lambda m: None)
    assert target != run_dir and target.name.startswith(f"{run_dir.name}__{agent}-")
    assert status(target).steps[-1].status in ("ok", "retry")
    assert (run_dir / "script.jsonl").read_text(encoding="utf-8") == before  # original untouched
    if agent == "factchecker":  # checked from scratch, not as a later round
        assert S.read_json(target / "factcheck.json", S.FactCheck).round == 1
