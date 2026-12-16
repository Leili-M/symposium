"""Audio helpers: silence, joining, WAV/MP3 export."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf


def silence(ms: int, rate: int) -> np.ndarray:
    return np.zeros(int(rate * ms / 1000), dtype=np.float32)


def tone(seconds: float, rate: int, freq: float) -> np.ndarray:
    """A soft beep, used as a placeholder voice in offline runs."""
    t = np.arange(int(seconds * rate)) / rate
    envelope = np.minimum(1.0, np.minimum(t, t[::-1]) * 20) if len(t) else t
    return (0.2 * np.sin(2 * np.pi * freq * t) * envelope).astype(np.float32)


def write_wav(path: Path, audio: np.ndarray, rate: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(path, audio, rate)
    return path


def has_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def wav_to_mp3(wav: Path, mp3: Path, bitrate: str = "128k") -> Path:
    if not has_ffmpeg():
        raise RuntimeError("ffmpeg not found; install it to export MP3")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-b:a", bitrate, str(mp3)],
        check=True,
    )
    return mp3


# Loudness ---------------------------------------------------------------------------


def loudness(audio: np.ndarray, rate: int) -> float | None:
    """Integrated loudness in LUFS (ITU-R BS.1770), or None for clips too short or silent."""
    import pyloudnorm as pyln

    if len(audio) < int(0.5 * rate):
        return None
    value = pyln.Meter(rate).integrated_loudness(audio.astype(np.float64))
    return float(value) if np.isfinite(value) else None


def gain_db(audio: np.ndarray, db: float) -> np.ndarray:
    return (audio * 10 ** (db / 20)).astype(np.float32)


def limit(audio: np.ndarray, rate: int, ceiling_db: float = -1.0, block_ms: int = 10) -> np.ndarray:
    """A simple true-peak limiter: measures each short block on a 4x oversampled copy and
    turns down only the blocks that would go over the ceiling, with a held and smoothed
    gain so the change is not audible as clicks."""
    from scipy.signal import resample_poly

    ceiling = 10 ** (ceiling_db / 20)
    if len(audio) == 0:
        return audio.astype(np.float32)
    up = np.abs(resample_poly(audio.astype(np.float64), 4, 1))
    if up.max() <= ceiling:
        return audio.astype(np.float32)
    block = max(1, int(rate * block_ms / 1000))
    n = -(-len(audio) // block)
    padded = np.pad(up, (0, n * block * 4 - len(up)))
    peaks = padded.reshape(n, block * 4).max(axis=1)
    gains = np.minimum(1.0, ceiling / np.maximum(peaks, 1e-9))
    # Hold each reduction for a few blocks on both sides, then interpolate per sample.
    hold = 3
    held = np.array([gains[max(0, i - hold) : i + hold + 1].min() for i in range(n)])
    centres = np.arange(n) * block + block / 2
    per_sample = np.interp(np.arange(len(audio)), centres, held)
    return (audio * per_sample).astype(np.float32)


def true_peak_db(audio: np.ndarray, oversample: int = 4) -> float:
    """Peak level in dBFS measured on a 4x oversampled signal, which catches the
    inter-sample peaks that MP3 encoding turns into clipping."""
    from scipy.signal import resample_poly

    if len(audio) == 0:
        return -np.inf
    peak = float(np.max(np.abs(resample_poly(audio.astype(np.float64), oversample, 1))))
    return 20 * np.log10(max(peak, 1e-12))


def normalize(audio: np.ndarray, rate: int, target_lufs: float, ceiling_db: float = -2.0) -> np.ndarray:
    """Bring the whole programme to TARGET_LUFS while keeping true peaks under the
    ceiling. Limiting lowers the loudness, so the gain before the limiter is found by
    bisection."""
    out = audio.astype(np.float32)
    current = loudness(out, rate)
    if current is None:
        return out
    return _reach(out, rate, target_lufs - current, target_lufs, ceiling_db)


def _reach(audio: np.ndarray, rate: int, start_gain: float, target: float, ceiling: float) -> np.ndarray:
    def render(g: float) -> np.ndarray:
        return limit(gain_db(audio, g), rate, ceiling)

    def level(x: np.ndarray) -> float:
        return loudness(x, rate) or -99.0

    lo, hi = start_gain, start_gain + 15.0
    best = render(lo)
    if level(best) >= target - 0.1:
        return best
    best = render(hi)
    for _ in range(9):
        mid = (lo + hi) / 2
        cand = render(mid)
        if level(cand) < target:
            lo = mid
        else:
            hi, best = mid, cand
    return best


def match_speakers(clips: dict[str, list[np.ndarray]], rate: int, target_lufs: float) -> dict[str, float]:
    """Gain in dB per speaker that brings each voice, measured over all its lines, to the
    same loudness. Kokoro voices differ by a few dB, which is tiring to listen to."""
    gains = {}
    for speaker, parts in clips.items():
        level = loudness(np.concatenate(parts), rate) if parts else None
        gains[speaker] = 0.0 if level is None else target_lufs - level
    return gains


def trim_bounds(
    audio: np.ndarray, rate: int, threshold_db: float = -45.0, keep_ms: int = 40
) -> tuple[int, int]:
    """First and last sample worth keeping: near-silence at both ends is cut, with a short
    margin left."""
    if len(audio) == 0:
        return 0, 0
    level = 10 ** (threshold_db / 20) * max(float(np.max(np.abs(audio))), 1e-9)
    loud = np.flatnonzero(np.abs(audio) > level)
    if len(loud) == 0:
        return 0, len(audio)
    keep = int(rate * keep_ms / 1000)
    return max(0, int(loud[0]) - keep), min(len(audio), int(loud[-1]) + keep + 1)


def trim(audio: np.ndarray, rate: int, threshold_db: float = -45.0, keep_ms: int = 40) -> np.ndarray:
    """Cut leading and trailing near-silence (TTS engines pad each clip), keeping a short
    margin, so pauses and overlaps between lines are what the script asks for."""
    a, b = trim_bounds(audio, rate, threshold_db, keep_ms)
    return audio[a:b]
