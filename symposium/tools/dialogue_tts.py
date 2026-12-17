"""Dia2 dialogue speech: renders a whole exchange at once, so tone, pauses and turn-taking
come from the model instead of being pieced together line by line.

Dia2 runs in its own environment (Python 3.13 with CUDA PyTorch), set up from
https://github.com/nari-labs/dia2 in a folder named by SYMPOSIUM_DIA2_DIR. This module
splits the script into chunks of about a minute (Dia2 makes at most 120 s per call,
voice prompts included), writes a job file and runs `scripts/dia2_render.py` there.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

from symposium.schemas import ScriptLine

ROOT = Path(__file__).resolve().parents[2]
RENDER_SCRIPT = ROOT / "scripts" / "dia2_render.py"

# Voice prompts: one sentence per speaker, spoken by Kokoro in the configured voice. Dia2
# continues in these voices, so host and expert sound the same in every chunk.
PROMPT_TEXT = {
    "host": (
        "Wait, really? So no information or matter can ever get back out to tell us what happened inside?"
    ),
    "expert": (
        "Since nothing travels faster than light, anything crossing that line is trapped forever. "
        "All paths lead deeper in."
    ),
}
TAG = {"host": "[S1]", "expert": "[S2]"}
# A '...' inside a line becomes a short silent break, which Dia2 honours; it is not a word,
# so it does not shift the word count used for line times.
BREAK = '<break time="0.3s"/>'
SEGMENT_BREAK = '<break time="0.8s"/>'  # between two segments that share a chunk
LEAD_IN = "Mm-hmm."
MIN_CHUNK_WORDS = 60  # a smaller piece (under ~25 s) joins the chunk before it
MERGE_SLACK = 1.1  # ...if the two together stay within 1.1x the chunk length (long chunks render slowly)
PAUSE_RE = re.compile(r"(\.\.\.|…)\s+(?=\S)")


def dia2_dir() -> Path | None:
    """The Dia2 install named in SYMPOSIUM_DIA2_DIR, if it has a Python environment."""
    from symposium.llm import load_env

    load_env()
    folder = os.environ.get("SYMPOSIUM_DIA2_DIR", "").strip()
    if not folder:
        return None
    path = Path(folder).expanduser()
    return path if dia2_python(path) is not None else None


def dia2_python(folder: Path) -> Path | None:
    for candidate in (folder / ".venv" / "Scripts" / "python.exe", folder / ".venv" / "bin" / "python"):
        if candidate.exists():
            return candidate
    return None


def spoken_words(text: str) -> list[str]:
    """Words as Dia2 counts them in its timestamps (its parser turns ':' into a space)."""
    return text.replace(":", " ").split()


@dataclass
class Chunk:
    lines: list[int]  # indices into the script
    text: str
    lead_in: int = 0  # words of a host lead-in said before the first line, cut out afterwards


def make_chunks(lines: list[ScriptLine], words_per_minute: int, max_seconds: float) -> list[Chunk]:
    """Group lines into chunks that Dia2 can render in one call. A new segment always starts
    a new chunk; inside a segment a chunk is closed before it would run too long.

    Dia2 swaps the two voices when a chunk opens with [S2] (the expert prompt is the last
    thing it heard, so the expert reads as a change of speaker). So a chunk that is too long
    is closed before its last host line where possible, and a chunk that still opens with
    the expert gets a short host lead-in, which is cut from the audio afterwards."""
    limit = max_seconds * words_per_minute / 60
    sizes = [len(spoken_words(x.text)) for x in lines]
    groups: list[list[int]] = []
    count = 0.0
    for i, line in enumerate(lines):
        n = sizes[i]
        new_segment = i > 0 and line.seg_id != lines[i - 1].seg_id
        if not groups or new_segment:
            groups.append([])
            count = 0.0
        elif count + n > limit and groups[-1]:
            group = groups[-1]
            hosts = [k for k, j in enumerate(group) if lines[j].speaker == "host" and k > 0]
            moved: list[int] = []
            if line.speaker != "host" and hosts:
                tail = group[hosts[-1] :]
                if sum(sizes[j] for j in tail) + n <= limit:
                    moved = tail
                    del group[hosts[-1] :]
            groups.append(moved)
            count = float(sum(sizes[j] for j in moved))
        groups[-1].append(i)
        count += n
    merged: list[list[int]] = []
    for g in groups:  # a scrap of a few words is not worth its own Dia2 call
        small = sum(sizes[j] for j in g) < MIN_CHUNK_WORDS
        if merged and small:
            if sum(sizes[j] for j in merged[-1] + g) <= MERGE_SLACK * limit:
                merged[-1] += g
                continue
        merged.append(g)
    chunks = []
    for g in merged:
        text = chunk_text([lines[i] for i in g])
        lead = 0
        if lines[g[0]].speaker != "host":
            text = f"{TAG['host']} {LEAD_IN} {text}"
            lead = len(spoken_words(LEAD_IN))
        chunks.append(Chunk(lines=g, text=text, lead_in=lead))
    return chunks


def chunk_text(lines: list[ScriptLine]) -> str:
    """'[S1] ... [S2] ...' with a tag only where the speaker changes."""
    parts, last, seg = [], None, None
    for line in lines:
        text = PAUSE_RE.sub(lambda m: f"{m.group(0).strip()} {BREAK} ", line.text.strip()).strip()
        if seg is not None and line.seg_id != seg:
            parts.append(SEGMENT_BREAK)
        seg = line.seg_id
        parts.append(text if line.speaker == last else f"{TAG[line.speaker]} {text}")
        last = line.speaker
    return " ".join(parts)


def line_starts(lines: list[ScriptLine], words: list[list], seconds: float, skip: int = 0) -> list[float]:
    """Start time of each line in a chunk, from Dia2's word start times; the first `skip`
    words are a lead-in. If the word count does not match the text, times are spread by
    word count instead."""
    counts = [len(spoken_words(x.text)) for x in lines]
    total = sum(counts)
    if len(words) == total + skip and words[skip:]:
        starts, k = [], skip
        for n in counts:
            starts.append(float(words[k][1]) if n else (starts[-1] if starts else 0.0))
            k += n
        return starts
    begin = seconds * skip / max(total + skip, 1)
    starts, acc = [], 0
    for n in counts:
        starts.append(begin + (seconds - begin) * acc / max(total, 1))
        acc += n
    return starts


def make_prompts(folder: Path, voices: dict[str, str], rate: int) -> dict[str, Path]:
    """Kokoro voice prompts with word times, written as WAV + JSON for dia2_render.py."""
    from symposium.tools.tts import KokoroTTS

    kokoro = KokoroTTS(rate)
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    for speaker in ("host", "expert"):
        wav = folder / f"{speaker}.wav"
        if not wav.exists() or not wav.with_suffix(".json").exists():
            audio, words = kokoro.say_with_words(PROMPT_TEXT[speaker], voices[speaker])
            peak = float(np.max(np.abs(audio))) or 1.0
            sf.write(wav, audio * (0.7 / peak), rate)
            wav.with_suffix(".json").write_text(json.dumps(words), encoding="utf-8")
        out[speaker] = wav
    return out


def render(chunks: list[Chunk], workdir: Path, cfg, voices: dict[str, str], rate: int, log=print):
    """Render every chunk with Dia2. Returns (audio, word times) per chunk."""
    folder = dia2_dir()
    if folder is None:
        raise RuntimeError("Dia2 not found: set SYMPOSIUM_DIA2_DIR to a Dia2 install")
    workdir.mkdir(parents=True, exist_ok=True)
    prompts = make_prompts(workdir / "prompts", voices, rate)
    d = cfg.voices.dia2
    job = {
        "model": d.model,
        "device": d.device,
        "cfg": d.cfg,
        "temperature": d.temperature,
        "top_k": d.top_k,
        "seed": d.seed,
        "cuda_graph": d.cuda_graph,
        "prefix_speaker_1": str(prompts["host"]),
        "prefix_speaker_2": str(prompts["expert"]),
        "chunks": [
            {"text": c.text, "out": str(workdir / f"chunk_{i:02d}.wav")} for i, c in enumerate(chunks, 1)
        ],
    }
    job_path = workdir / "job.json"
    job_path.write_text(json.dumps(job, ensure_ascii=False, indent=1), encoding="utf-8")
    env = os.environ | {
        "HF_HOME": str(folder / ".hf"),
        "HF_HUB_OFFLINE": os.environ.get("HF_HUB_OFFLINE", "1"),
        "PYTHONIOENCODING": "utf-8",
    }
    proc = subprocess.Popen(
        [str(dia2_python(folder)), str(RENDER_SCRIPT), str(job_path)],
        cwd=folder,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    tail: list[str] = []
    for out_line in proc.stdout or []:
        out_line = out_line.rstrip()
        tail = (tail + [out_line])[-20:]
        if out_line.startswith(("chunk ", "loaded ")):
            log(f"    dia2 {out_line}")
    if proc.wait() != 0:
        raise RuntimeError("Dia2 failed:\n" + "\n".join(tail))
    results = []
    for c in job["chunks"]:
        audio, sr = sf.read(c["out"], dtype="float32")
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        if sr != rate:
            raise RuntimeError(f"Dia2 wrote {sr} Hz audio, expected {rate}")
        words = json.loads(Path(c["out"]).with_suffix(".words.json").read_text(encoding="utf-8"))
        results.append((audio, words))
    return results


def available() -> bool:
    return dia2_dir() is not None and RENDER_SCRIPT.exists()
