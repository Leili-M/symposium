"""Voice: renders every script line, evens out the two voices, adds pauses, joins the
lines, brings the episode to the target loudness and exports it.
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


def run(run_dir: Path, cfg: Config, llm: LLM) -> StepResult:
    run_dir = Path(run_dir)
    meter = Meter(llm)
    rate = cfg.voices.sample_rate
    target = cfg.audio.target_lufs
    voices = {"host": cfg.voices.host, "expert": cfg.voices.expert}
    engine, note = pick_engine(cfg)

    lines = read_jsonl(path(run_dir, "script"), ScriptLine)
    clips = [engine.say(line.text, voices[line.speaker], line.speaker) for line in lines]

    by_speaker: dict[str, list[np.ndarray]] = {}
    for line, clip in zip(lines, clips, strict=True):
        by_speaker.setdefault(line.speaker, []).append(clip)
    gains = audio.match_speakers(by_speaker, rate, target)
    clips = [audio.gain_db(c, gains[line.speaker]) for line, c in zip(lines, clips, strict=True)]

    parts, spans, t = [], [], 0
    for line, clip in zip(lines, clips, strict=True):
        spans.append((line, t, t + len(clip)))
        pause = audio.silence(line.pause_after_ms, rate)
        parts += [clip, pause]
        t += len(clip) + len(pause)
    episode = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
    episode = audio.normalize(episode, rate, target)
    level = audio.loudness(episode, rate)

    # Per-line files are cut from the finished episode, so they match what is heard.
    timings = []
    for line, start, end in spans:
        rel = f"audio/lines/{line.line_id}.wav"
        audio.write_wav(run_dir / rel, episode[start:end], rate)
        timings.append(
            LineTiming(
                line_id=line.line_id,
                speaker=line.speaker,
                start_s=round(start / rate, 3),
                end_s=round(end / rate, 3),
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
