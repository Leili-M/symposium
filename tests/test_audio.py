"""Loudness, limiting and show notes."""

import numpy as np
import pytest

from symposium import schemas as S
from symposium.pipeline import make_episode
from symposium.tools import audio

RATE = 24000


def noise(seconds, level, seed=0):
    rng = np.random.default_rng(seed)
    return (level * rng.standard_normal(int(seconds * RATE))).astype(np.float32)


def test_normalize_hits_target_and_keeps_peaks_under_ceiling():
    loud = noise(5, 0.5)
    out = audio.normalize(loud, RATE, -16)
    assert abs(audio.loudness(out, RATE) - (-16)) < 0.5
    assert audio.true_peak_db(out) <= -1.5


def test_speakers_are_brought_to_the_same_level():
    clips = {"host": [noise(2, 0.02, 1)], "expert": [noise(2, 0.2, 2)]}
    gains = audio.match_speakers(clips, RATE, -20)
    host = audio.loudness(audio.gain_db(clips["host"][0], gains["host"]), RATE)
    expert = audio.loudness(audio.gain_db(clips["expert"][0], gains["expert"]), RATE)
    assert abs(host - expert) < 0.5


def test_short_or_silent_audio_has_no_loudness():
    assert audio.loudness(noise(0.1, 0.1), RATE) is None
    assert audio.loudness(np.zeros(RATE, dtype=np.float32), RATE) is None


@pytest.fixture(scope="module")
def run_dir(tmp_path_factory):
    return make_episode(
        "Black holes", fake_llm=True, runs_dir=tmp_path_factory.mktemp("runs"), log=lambda m: None
    )


def test_episode_records_length_and_loudness(run_dir):
    t = S.read_json(run_dir / "audio" / "timings.json", S.Timings)
    assert t.duration_s and t.duration_s >= t.lines[-1].end_s
    assert t.loudness_lufs == pytest.approx(-16, abs=1)
    assert set(t.speaker_gain_db) == {"host", "expert"}


def test_show_notes_list_segments_and_cited_sources(run_dir):
    md = (run_dir / "show_notes.md").read_text(encoding="utf-8")
    outline = S.read_json(run_dir / "outline.json", S.Outline)
    assert md.startswith(f"# {outline.title}")
    assert all(seg.title in md for seg in outline.segments)
    notes = {n.note_id: n for n in S.read_jsonl(run_dir / "notes.jsonl", S.Note)}
    cited = {
        notes[i].source_url for x in S.read_jsonl(run_dir / "script.jsonl", S.ScriptLine) for i in x.note_ids
    }
    assert cited and all(url in md for url in cited)
    assert "## Fact check" in md and "**0:00**" in md
    assert all(seg.takeaway not in md for seg in outline.segments)  # unchecked outline text stays out
