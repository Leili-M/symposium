"""Text to speech with Kokoro, with a tone placeholder for offline runs."""

from __future__ import annotations

import numpy as np

from symposium.tools.audio import tone

TONE_FREQ = {"host": 660.0, "expert": 440.0}


class ToneTTS:
    """Placeholder voice: one beep per line, length from the word count."""

    name = "tone"

    def __init__(self, rate: int):
        self.rate = rate

    def say(self, text: str, voice: str, speaker: str) -> np.ndarray:
        seconds = min(0.15 + 0.04 * len(text.split()), 1.2)
        return tone(seconds, self.rate, TONE_FREQ.get(speaker, 550.0))


class KokoroTTS:
    name = "kokoro"

    def __init__(self, rate: int = 24000):
        from kokoro import KPipeline  # heavy import, only when real speech is needed

        self.rate = rate
        self._KPipeline = KPipeline
        self._pipes: dict[str, object] = {}

    def say(self, text: str, voice: str, speaker: str) -> np.ndarray:
        lang = voice[0]
        if lang not in self._pipes:
            self._pipes[lang] = self._KPipeline(lang_code=lang, repo_id="hexgrad/Kokoro-82M")
        chunks = []
        for result in self._pipes[lang](text, voice=voice):
            audio = result[2]
            if hasattr(audio, "detach"):
                audio = audio.detach().cpu().numpy()
            chunks.append(np.asarray(audio, dtype=np.float32))
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
