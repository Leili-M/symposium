"""Kokoro voice test: render about 30 s of a two-voice dialogue and measure speed.

Writes samples/voices.wav and prints the real-time factor (RTF = synthesis time / audio
length; below 1.0 means faster than real time).

Usage:
    python scripts/voice_test.py                              # default pair from configs/default.yaml
    python scripts/voice_test.py --host af_bella --expert am_fenrir
    python scripts/voice_test.py --audition                   # one sentence per candidate voice
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import yaml

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
RATE = 24000

DIALOGUE = [
    ("host", "Welcome back to Symposium. Today we are falling into a black hole, at least in theory."),
    (
        "expert",
        "Happy to be here. A black hole is a region where gravity is so strong that nothing, not even light, can escape.",
    ),
    ("host", "Wait, so nothing gets out? How does something like that even form?"),
    (
        "expert",
        "Most stellar black holes form when a very massive star runs out of fuel and its core collapses under its own weight.",
    ),
    ("host", "And how big are we talking? Planet sized? Galaxy sized?"),
    (
        "expert",
        "It depends. Stellar black holes are a few times the mass of the Sun, while the one at the centre of our galaxy is about four million solar masses.",
    ),
    ("host", "Four million. That is hard to picture. Let's slow down and take it step by step."),
]

CANDIDATES = [
    "af_heart",
    "af_bella",
    "af_nicole",
    "af_sarah",
    "am_michael",
    "am_fenrir",
    "am_puck",
    "am_adam",
    "bf_emma",
    "bf_isabella",
    "bm_george",
    "bm_fable",
]
AUDITION_TEXT = "Hi, I'm one of the voices you could pick for Symposium. How do I sound?"


def to_numpy(audio) -> np.ndarray:
    if hasattr(audio, "detach"):
        audio = audio.detach().cpu().numpy()
    return np.asarray(audio, dtype=np.float32)


class Synth:
    def __init__(self):
        from kokoro import KPipeline

        self._KPipeline = KPipeline
        self._pipes: dict[str, object] = {}

    def pipe(self, voice: str):
        lang = voice[0]  # a = American English, b = British English
        if lang not in self._pipes:
            self._pipes[lang] = self._KPipeline(lang_code=lang)
        return self._pipes[lang]

    def say(self, text: str, voice: str, speed: float = 1.0) -> np.ndarray:
        chunks = [to_numpy(r[2]) for r in self.pipe(voice)(text, voice=voice, speed=speed)]
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)


def audition(synth: Synth) -> None:
    out = SAMPLES / "audition"
    out.mkdir(parents=True, exist_ok=True)
    for v in CANDIDATES:
        try:
            audio = synth.say(AUDITION_TEXT, v)
            sf.write(out / f"{v}.wav", audio, RATE)
            print(f"  {v:<12} {len(audio) / RATE:5.1f} s -> samples/audition/{v}.wav")
        except Exception as e:  # noqa: BLE001
            print(f"  {v:<12} failed: {e}")


def main() -> int:
    cfg = yaml.safe_load((ROOT / "configs" / "default.yaml").read_text())["voices"]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=cfg["host"])
    ap.add_argument("--expert", default=cfg["expert"])
    ap.add_argument("--pause-ms", type=int, default=300)
    ap.add_argument("--audition", action="store_true", help="render one sentence per candidate voice")
    args = ap.parse_args()

    SAMPLES.mkdir(exist_ok=True)
    print("Loading Kokoro (first run downloads the model, about 330 MB)...", flush=True)
    t_load = time.perf_counter()
    synth = Synth()
    synth.pipe(args.host)
    synth.pipe(args.expert)
    print(f"Loaded in {time.perf_counter() - t_load:.1f} s")

    if args.audition:
        audition(synth)
        return 0

    voices = {"host": args.host, "expert": args.expert}
    silence = np.zeros(int(RATE * args.pause_ms / 1000), dtype=np.float32)
    parts, synth_time = [], 0.0
    for speaker, text in DIALOGUE:
        t0 = time.perf_counter()
        audio = synth.say(text, voices[speaker])
        synth_time += time.perf_counter() - t0
        parts += [audio, silence]
        print(f"  {speaker:<6} {voices[speaker]:<12} {len(audio) / RATE:5.1f} s", flush=True)

    episode = np.concatenate(parts)
    duration = len(episode) / RATE
    sf.write(SAMPLES / "voices.wav", episode, RATE)
    rtf = synth_time / duration
    print(f"\nWrote samples/voices.wav: {duration:.1f} s of audio")
    print(f"Synthesis time {synth_time:.1f} s, real-time factor {rtf:.2f}")
    print(f"Estimated time for an 8-minute episode: {rtf * 8:.1f} min")
    print(f"\nFor docs/DECISIONS.md: host={args.host}, expert={args.expert}, RTF={rtf:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
