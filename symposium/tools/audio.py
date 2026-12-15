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
