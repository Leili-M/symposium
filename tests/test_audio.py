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


def _line(i, speaker, delivery="turn", pause=300):
    return S.ScriptLine(
        line_id=f"L{i:03d}", seg_id="s1", speaker=speaker, text="x", delivery=delivery, pause_after_ms=pause
    )


def test_place_overlaps_interruptions_and_backchannels():
    from symposium.agents.voice.agent import INTERRUPT_GAP_MS, place

    lines = [
        _line(1, "host"),
        _line(2, "expert"),
        _line(3, "host", "backchannel"),
        _line(4, "host", "interrupt"),
        _line(5, "expert"),
    ]
    n = RATE  # every clip one second
    starts = place(lines, [n, 2 * n, n // 4, n, n], RATE, overlap_ms=350)
    pause = int(RATE * 0.3)
    assert starts[1] == n + pause  # a normal turn waits for the pause
    assert starts[1] < starts[2] < starts[1] + 2 * n  # the backchannel sits under the expert line
    assert starts[3] == starts[1] + 2 * n - int(RATE * 0.35)  # cuts in before it ends
    plain = place(lines, [n, 2 * n, n // 4, n, n], RATE)
    assert plain[3] == plain[1] + 2 * n + int(RATE * INTERRUPT_GAP_MS / 1000)  # no overlap, no pause
    assert starts[4] == starts[3] + n + pause  # the backchannel did not move the timeline


def test_trim_removes_padding():
    clip = np.concatenate([np.zeros(RATE), noise(1, 0.3), np.zeros(RATE)])
    assert len(audio.trim(clip, RATE)) < 1.2 * RATE


def test_dialogue_chunks_follow_segments_and_length():
    from symposium.tools import dialogue_tts as dt

    def ln(i, seg, speaker, words):
        return S.ScriptLine(line_id=f"L{i:03d}", seg_id=seg, speaker=speaker, text=" ".join(["word"] * words))

    lines = [
        ln(1, "s1", "host", 10),
        ln(2, "s1", "expert", 100),
        ln(3, "s1", "host", 100),
        ln(4, "s2", "expert", 5),
        ln(5, "s3", "expert", 70),
    ]
    chunks = dt.make_chunks(lines, words_per_minute=160, max_seconds=60)  # 160 words per chunk
    # s2 is a scrap, so it joins the chunk before it after a longer break
    assert [c.lines for c in chunks] == [[0, 1], [2, 3], [4]]
    assert chunks[0].text.startswith("[S1] word") and "[S2] word" in chunks[0].text
    assert '<break time="0.8s"/> [S2] word' in chunks[1].text
    # the expert opens s3, so that chunk gets a host lead-in that is cut out later
    assert chunks[2].text.startswith("[S1] Mm-hmm. [S2] word") and chunks[2].lead_in == 1
    assert all(c.text.startswith("[S1]") for c in chunks)


def test_long_chunk_closes_before_a_host_line():
    from symposium.tools import dialogue_tts as dt

    def ln(i, speaker, words):
        return S.ScriptLine(line_id=f"L{i:03d}", seg_id="s1", speaker=speaker, text=" ".join(["w"] * words))

    lines = [
        ln(1, "host", 10),
        ln(2, "expert", 80),
        ln(3, "host", 10),
        ln(4, "expert", 40),
        ln(5, "expert", 60),
    ]
    chunks = dt.make_chunks(lines, words_per_minute=160, max_seconds=60)  # 160 words per chunk
    assert [c.lines for c in chunks] == [[0, 1], [2, 3, 4]]
    assert all(c.lead_in == 0 and c.text.startswith("[S1]") for c in chunks)


def test_chunk_text_tags_only_speaker_changes():
    from symposium.tools import dialogue_tts as dt

    lines = [
        S.ScriptLine(line_id="L001", seg_id="s1", speaker="host", text="So gravity just—"),
        S.ScriptLine(line_id="L002", seg_id="s1", speaker="expert", text="Takes over."),
        S.ScriptLine(line_id="L003", seg_id="s1", speaker="expert", text="Hmm... completely."),
    ]
    assert (
        dt.chunk_text(lines)
        == '[S1] So gravity just— [S2] Takes over. Hmm... <break time="0.3s"/> completely.'
    )


def test_line_starts_from_word_times_or_by_share():
    from symposium.tools import dialogue_tts as dt

    lines = [
        S.ScriptLine(line_id="L001", seg_id="s1", speaker="host", text="Is it: curved?"),
        S.ScriptLine(line_id="L002", seg_id="s1", speaker="expert", text="Yes it is."),
    ]
    words = [["Is", 0.0], ["it", 0.3], ["curved?", 0.6], ["Yes", 1.5], ["it", 1.8], ["is.", 2.0]]
    assert dt.line_starts(lines, words, 3.0) == [0.0, 1.5]
    assert dt.line_starts(lines, words[:4], 3.0) == [0.0, 1.5]  # mismatch: spread by word count
    lead = [["Mm-hmm.", 0.0]] + [[w, t + 0.5] for w, t in words]
    assert dt.line_starts(lines, lead, 3.5, skip=1) == [0.5, 2.0]


def test_site_exports_player_and_episode(run_dir, tmp_path):
    import json

    from symposium.tools import site

    out = site.build([run_dir], tmp_path / "site", allow_fake=True)
    assert (out / "index.html").exists() and (out / "player.js").exists()
    index = json.loads((out / "episodes" / "index.json").read_text(encoding="utf-8"))
    assert [e["id"] for e in index["episodes"]] == [run_dir.name]
    ep = json.loads((out / "episodes" / run_dir.name / "episode.json").read_text(encoding="utf-8"))
    assert ep["lines"] and all(x["end"] >= x["start"] for x in ep["lines"])
    cited = {n for x in ep["lines"] for n in x["cites"]}
    assert cited == {s["n"] for s in ep["sources"]}
    assert (out / "episodes" / run_dir.name / "episode.mp3").exists()
    # test runs stay out unless asked for, and a rebuild drops episodes from before
    out = site.build([run_dir], tmp_path / "site")
    assert not (out / "episodes" / run_dir.name).exists()


def test_a_small_scrap_joins_the_chunk_before_it():
    from symposium.tools import dialogue_tts as dt

    def ln(i, speaker, words):
        return S.ScriptLine(line_id=f"L{i:03d}", seg_id="s1", speaker=speaker, text=" ".join(["w"] * words))

    lines = [ln(1, "host", 10), ln(2, "expert", 140), ln(3, "host", 12)]
    chunks = dt.make_chunks(lines, words_per_minute=160, max_seconds=60)
    assert [c.lines for c in chunks] == [[0, 1, 2]]
