"""Text to speech with Kokoro, with a tone placeholder for offline runs."""

from __future__ import annotations

import numpy as np

from symposium.tools.audio import tone

TONE_FREQ = {"host": 660.0, "expert": 440.0}

# Kokoro has no emotion control, but its speaking rate is adjustable: a small change per
# style makes excited lines quicker and thoughtful ones slower, which is most of what a
# listener hears as tone in a flat voice.
STYLE_SPEED = {
    "neutral": 1.0,
    "curious": 1.04,
    "excited": 1.1,
    "surprised": 1.06,
    "thoughtful": 0.93,
    "laughing": 1.08,
    "serious": 0.95,
}


class ToneTTS:
    """Placeholder voice: one beep per line, length from the word count."""

    name = "tone"

    def __init__(self, rate: int):
        self.rate = rate

    def say(self, text: str, voice: str, speaker: str, style: str = "neutral") -> np.ndarray:
        seconds = min(0.15 + 0.04 * len(text.split()), 1.2)
        return tone(seconds, self.rate, TONE_FREQ.get(speaker, 550.0))


class KokoroTTS:
    name = "kokoro"

    def __init__(self, rate: int = 24000):
        from kokoro import KPipeline  # heavy import, only when real speech is needed

        self.rate = rate
        self._KPipeline = KPipeline
        self._pipes: dict[str, object] = {}

    def say(self, text: str, voice: str, speaker: str, style: str = "neutral") -> np.ndarray:
        lang = voice[0]
        if lang not in self._pipes:
            self._pipes[lang] = self._KPipeline(lang_code=lang, repo_id="hexgrad/Kokoro-82M")
        chunks = []
        speed = STYLE_SPEED.get(style, 1.0)
        for result in self._pipes[lang](text, voice=voice, speed=speed):
            audio = result[2]
            if hasattr(audio, "detach"):
                audio = audio.detach().cpu().numpy()
            chunks.append(np.asarray(audio, dtype=np.float32))
        return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
