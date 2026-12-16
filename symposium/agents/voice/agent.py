"""Voice: renders every script line, evens out the two voices, places the lines on one
timeline (pauses, interruptions that overlap, quiet backchannels under the other
speaker), brings the episode to the target loudness and exports it.
Uses Kokoro for real runs and placeholder beeps in --fake-llm runs."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from symposium.agents.base import Meter, path
from symposium.config import Config
from symposium.llm import LLM
from symposium.schemas import LineTiming, ScriptLine, StepResult, Timings, read_jsonl, write_json
from symposium.tools import audio
from symposium.tools.tts import KokoroTTS, ToneTTS


def pick_engine(cfg: Config):
    if cfg.fake_llm:
        return ToneTTS(cfg.voices.sample_rate), ""
    try:
        return KokoroTTS(cfg.voices.sample_rate), ""
    except ImportError as e:
        return ToneTTS(cfg.voices.sample_rate), f"Kokoro not available ({e}); used beeps"


BACKCHANNEL_DB = -7.0  # a listener's "mm-hm" sits under the speaker, not on top
INTERRUPT_GAP_MS = 60  # with no overlap, an interruption follows almost at once


def place(lines: list[ScriptLine], lengths: list[int], rate: int, overlap_ms: int = 0) -> list[int]:
    """Start sample of every line. A turn follows the previous turn and its pause; an
    interruption starts OVERLAP_MS before the line it cuts into ends (or a moment after it
    when OVERLAP_MS is 0, with no pause); a backchannel sits
    about 60% into the line it reacts to and does not move the timeline."""
    starts: list[int] = []
    cursor = 0
    prev: tuple[int, int] | None = None  # start and length of the last non-backchannel line
    for line, n in zip(lines, lengths, strict=True):
        if line.delivery == "backchannel" and prev is not None:
            p_start, p_len = prev
            starts.append(p_start + max(0, min(int(0.6 * p_len), p_len - n)))
            continue
        if line.delivery == "interrupt" and prev is not None:
            p_start, p_len = prev
            if overlap_ms > 0:
                st = p_start + p_len - min(int(rate * overlap_ms / 1000), p_len // 3)
            else:
                st = p_start + p_len + int(rate * INTERRUPT_GAP_MS / 1000)
        else:
            st = cursor
        starts.append(st)
        prev = (st, n)
        cursor = st + n + int(rate * line.pause_after_ms / 1000)
    return starts


def run(run_dir: Path, cfg: Config, llm: LLM) -> StepResult:
    run_dir = Path(run_dir)
    meter = Meter(llm)
    rate = cfg.voices.sample_rate
    target = cfg.audio.target_lufs
    voices = {"host": cfg.voices.host, "expert": cfg.voices.expert}
    engine, note = pick_engine(cfg)

    lines = read_jsonl(path(run_dir, "script"), ScriptLine)
    clips = [
        audio.trim(engine.say(line.text, voices[line.speaker], line.speaker, line.style), rate)
        for line in lines
    ]

    by_speaker: dict[str, list[np.ndarray]] = {}
    for line, clip in zip(lines, clips, strict=True):
        by_speaker.setdefault(line.speaker, []).append(clip)
    gains = audio.match_speakers(by_speaker, rate, target)
    clips = [audio.gain_db(c, gains[line.speaker]) for line, c in zip(lines, clips, strict=True)]

    starts = place(lines, [len(c) for c in clips], rate, cfg.audio.interrupt_overlap_ms)
    end = max((st + len(c) for st, c in zip(starts, clips, strict=True)), default=0)
    episode = np.zeros(end + int(rate * lines[-1].pause_after_ms / 1000) if lines else 0, dtype=np.float32)
    for line, st, clip in zip(lines, starts, clips, strict=True):
        quiet = audio.gain_db(clip, BACKCHANNEL_DB) if line.delivery == "backchannel" else clip
        episode[st : st + len(clip)] += quiet
    before = audio.loudness(episode, rate)
    episode = audio.normalize(episode, rate, target)
    level = audio.loudness(episode, rate)
    overall = 0.0 if before is None or level is None else level - before

    # Per-line files hold each voice on its own (no overlap from the other speaker), at the
    # level it has in the episode, for lip sync and checks.
    timings = []
    for line, st, clip in zip(lines, starts, clips, strict=True):
        rel = f"audio/lines/{line.line_id}.wav"
        audio.write_wav(run_dir / rel, audio.gain_db(clip, overall), rate)
        timings.append(
            LineTiming(
                line_id=line.line_id,
                speaker=line.speaker,
                start_s=round(st / rate, 3),
                end_s=round((st + len(clip)) / rate, 3),
                file=rel,
            )
        )
    duration = len(episode) / rate
    wav = audio.write_wav(run_dir / "audio" / "episode.wav", episode, rate)
    record = Timings(
        sample_rate=rate,
        voices=voices,
        lines=timings,
        duration_s=round(duration, 2),
        loudness_lufs=None if level is None else round(level, 1),
        speaker_gain_db={k: round(v, 1) for k, v in gains.items()},
    )
    outputs = [write_json(path(run_dir, "timings"), record)]
    if audio.has_ffmpeg():
        outputs.append(audio.wav_to_mp3(wav, run_dir / "audio" / "episode.mp3"))
        wav.unlink()
    else:
        outputs.append(wav)
        note = (note + "; " if note else "") + "ffmpeg not found, kept episode.wav"
    minutes, seconds = divmod(round(duration), 60)
    loud = "n/a" if level is None else f"{level:.1f} LUFS"
    msg = f"{engine.name}, {minutes}:{seconds:02d}, {loud}" + (f"; {note}" if note else "")
    return meter.result(outputs, run_dir, message=msg)
