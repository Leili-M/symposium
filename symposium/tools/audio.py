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
    """A simple peak limiter: turns down only the short blocks that would go over the
    ceiling, with a smoothed gain so the change is not audible as clicks."""
    ceiling = 10 ** (ceiling_db / 20)
    if len(audio) == 0 or np.max(np.abs(audio)) <= ceiling:
        return audio.astype(np.float32)
    block = max(1, int(rate * block_ms / 1000))
    n = -(-len(audio) // block)
    padded = np.pad(np.abs(audio), (0, n * block - len(audio)))
    peaks = padded.reshape(n, block).max(axis=1)
    gains = np.minimum(1.0, ceiling / np.maximum(peaks, 1e-9))
    # Hold each reduction for a few blocks on both sides, then interpolate per sample.
    hold = 3
    held = np.array([gains[max(0, i - hold) : i + hold + 1].min() for i in range(n)])
    centres = np.arange(n) * block + block / 2
    per_sample = np.interp(np.arange(len(audio)), centres, held)
    return np.clip(audio * per_sample, -ceiling, ceiling).astype(np.float32)


def normalize(audio: np.ndarray, rate: int, target_lufs: float, ceiling_db: float = -1.0) -> np.ndarray:
    """Bring the whole programme to TARGET_LUFS, then keep the peaks under the ceiling."""
    current = loudness(audio, rate)
    if current is None:
        return audio.astype(np.float32)
    return limit(gain_db(audio, target_lufs - current), rate, ceiling_db)


def match_speakers(clips: dict[str, list[np.ndarray]], rate: int, target_lufs: float) -> dict[str, float]:
    """Gain in dB per speaker that brings each voice, measured over all its lines, to the
    same loudness. Kokoro voices differ by a few dB, which is tiring to listen to."""
    gains = {}
    for speaker, parts in clips.items():
        level = loudness(np.concatenate(parts), rate) if parts else None
        gains[speaker] = 0.0 if level is None else target_lufs - level
    return gains
