"""Voice: renders every script line, adds pauses, joins them and exports the episode.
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
    voices = {"host": cfg.voices.host, "expert": cfg.voices.expert}
    engine, note = pick_engine(cfg)

    lines = read_jsonl(path(run_dir, "script"), ScriptLine)
    parts, timings, t = [], [], 0.0
    for line in lines:
        clip = engine.say(line.text, voices[line.speaker], line.speaker)
        rel = f"audio/lines/{line.line_id}.wav"
        audio.write_wav(run_dir / rel, clip, rate)
        start, end = t, t + len(clip) / rate
        timings.append(
            LineTiming(
                line_id=line.line_id,
                speaker=line.speaker,
                start_s=round(start, 3),
                end_s=round(end, 3),
                file=rel,
            )
        )
        pause = audio.silence(line.pause_after_ms, rate)
        parts += [clip, pause]
        t = end + len(pause) / rate

    episode = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
    wav = audio.write_wav(run_dir / "audio" / "episode.wav", episode, rate)
    outputs = [write_json(path(run_dir, "timings"), Timings(sample_rate=rate, voices=voices, lines=timings))]
    if audio.has_ffmpeg():
        outputs.append(audio.wav_to_mp3(wav, run_dir / "audio" / "episode.mp3"))
        wav.unlink()
    else:
        outputs.append(wav)
        note = (note + "; " if note else "") + "ffmpeg not found, kept episode.wav"
    msg = f"{engine.name}, {t:.1f} s" + (f"; {note}" if note else "")
    return meter.result(outputs, run_dir, message=msg)
