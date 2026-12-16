"""Voice: turns the script into the episode audio.

Two engines:
- Dia2 (when installed, see SYMPOSIUM_DIA2_DIR): renders the conversation a minute at a
  time with both speakers together, so tone, hesitations and turn-taking come from the
  model. Kokoro voice prompts keep the two voices the same across chunks.
- Kokoro (fallback, and the --fake-llm beeps): renders each line alone, levels the two
  voices and places the lines on one timeline with pauses and quiet backchannels.

Either way the episode is brought to the target loudness with a true-peak limiter, every
line gets its own WAV and start/end time, and the MP3 is exported.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from symposium.agents.base import Meter, path
from symposium.config import Config
from symposium.llm import LLM
from symposium.schemas import LineTiming, ScriptLine, StepResult, Timings, read_jsonl, write_json
from symposium.tools import audio
from symposium.tools.tts import KokoroTTS, ToneTTS

BACKCHANNEL_DB = -7.0  # a listener's "mm-hm" sits under the speaker, not on top
INTERRUPT_GAP_MS = 60  # with no overlap, an interruption follows almost at once
LEAD_IN_MARGIN_S = 0.04  # keep a little air before the first word after a cut lead-in


def pick_engine(cfg: Config):
    """('dia2', None), or ('kokoro'/'tone', line engine), plus a note for the log."""
    if cfg.fake_llm:
        return "tone", ToneTTS(cfg.voices.sample_rate), ""
    want = cfg.voices.engine
    if want in ("auto", "dia2"):
        from symposium.tools import dialogue_tts

        if dialogue_tts.available():
            return "dia2", None, ""
        if want == "dia2":
            raise RuntimeError(
                "voices.engine is dia2 but SYMPOSIUM_DIA2_DIR does not point to a Dia2 install"
            )
    try:
        return "kokoro", KokoroTTS(cfg.voices.sample_rate), ""
    except ImportError as e:
        return "tone", ToneTTS(cfg.voices.sample_rate), f"Kokoro not available ({e}); used beeps"


def place(lines: list[ScriptLine], lengths: list[int], rate: int, overlap_ms: int = 0) -> list[int]:
    """Start sample of every line. A turn follows the previous turn and its pause; an
    interruption starts OVERLAP_MS before the line it cuts into ends (or a moment after it
    when OVERLAP_MS is 0, with no pause); a backchannel sits about 60% into the line it
    reacts to and does not move the timeline."""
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


def by_lines(lines: list[ScriptLine], engine, cfg: Config, voices: dict[str, str]):
    """Kokoro (or beeps): one clip per line on a timeline. Returns the episode, the start
    and end sample of every line, each line's own clip, and the gain per speaker."""
    rate, target = cfg.voices.sample_rate, cfg.audio.target_lufs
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
    spans = [(st, st + len(c)) for st, c in zip(starts, clips, strict=True)]
    return episode, spans, clips, gains


def by_dialogue(lines: list[ScriptLine], run_dir: Path, cfg: Config, voices: dict[str, str], log):
    """Dia2: whole chunks of conversation. Line times come from Dia2's word times; a line's
    own clip is cut from its chunk."""
    from symposium.tools import dialogue_tts as dt

    rate = cfg.voices.sample_rate
    chunks = dt.make_chunks(lines, cfg.audio.words_per_minute, cfg.voices.dia2.chunk_seconds)
    log(f"    dia2: {len(chunks)} chunk(s)")
    rendered = dt.render(chunks, run_dir / "audio" / "dia2", cfg, voices, rate, log=log)
    parts: list[np.ndarray] = []
    spans: list[tuple[int, int]] = [(0, 0)] * len(lines)
    cursor = 0
    for c_i, (chunk, (wave, words)) in enumerate(zip(chunks, rendered, strict=True)):
        cut, stop = audio.trim_bounds(wave, rate)
        chunk_lines = [lines[i] for i in chunk.lines]
        found = dt.line_starts(chunk_lines, words, stop / rate, skip=chunk.lead_in)
        if chunk.lead_in:  # drop the host lead-in that only sets the voices straight
            cut = min(stop, max(cut, int((found[0] - LEAD_IN_MARGIN_S) * rate)))
        wave = wave[cut:stop]  # word times count from the untrimmed start, so shift them
        starts = [min(len(wave), max(0, int(s * rate) - cut)) for s in found]
        ends = starts[1:] + [len(wave)]
        for i, st, en in zip(chunk.lines, starts, ends, strict=True):
            spans[i] = (cursor + st, cursor + max(st, en))
        last = c_i == len(chunks) - 1
        new_segment = not last and lines[chunks[c_i + 1].lines[0]].seg_id != chunk_lines[-1].seg_id
        gap = chunk_lines[-1].pause_after_ms if new_segment else cfg.voices.dia2.gap_ms
        pause = audio.silence(0 if last else gap, rate)
        parts += [wave, pause]
        cursor += len(wave) + len(pause)
    episode = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
    clips = [episode[a:b] for a, b in spans]
    return episode, spans, clips, {}


def run(run_dir: Path, cfg: Config, llm: LLM, log=print) -> StepResult:
    run_dir = Path(run_dir)
    meter = Meter(llm)
    rate = cfg.voices.sample_rate
    target = cfg.audio.target_lufs
    voices = {"host": cfg.voices.host, "expert": cfg.voices.expert}
    name, engine, note = pick_engine(cfg)
    lines = read_jsonl(path(run_dir, "script"), ScriptLine)

    if name == "dia2":
        episode, spans, clips, gains = by_dialogue(lines, run_dir, cfg, voices, log)
    else:
        episode, spans, clips, gains = by_lines(lines, engine, cfg, voices)

    before = audio.loudness(episode, rate)
    episode = audio.normalize(episode, rate, target)
    level = audio.loudness(episode, rate)
    overall = 0.0 if before is None or level is None else level - before

    # Per-line files hold each line on its own where the engine allows it (Kokoro), at the
    # level it has in the episode, for lip sync and checks.
    timings = []
    for line, (st, en), clip in zip(lines, spans, clips, strict=True):
        rel = f"audio/lines/{line.line_id}.wav"
        audio.write_wav(run_dir / rel, audio.gain_db(clip, overall), rate)
        timings.append(
            LineTiming(
                line_id=line.line_id,
                speaker=line.speaker,
                start_s=round(st / rate, 3),
                end_s=round(en / rate, 3),
                file=rel,
            )
        )
    duration = len(episode) / rate
    wav = audio.write_wav(run_dir / "audio" / "episode.wav", episode, rate)
    record = Timings(
        sample_rate=rate,
        voices=voices | {"engine": name},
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
    msg = f"{name}, {minutes}:{seconds:02d}, {loud}" + (f"; {note}" if note else "")
    return meter.result(outputs, run_dir, message=msg)
