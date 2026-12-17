"""Run configuration: configs/default.yaml and configs/models.yaml merged into one object."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "configs"


class EpisodeCfg(BaseModel):
    target_minutes: float = 8
    segments: int = 4
    audience: str = "beginner"
    style: str = "explainer"
    language: str = "en"


class ResearchCfg(BaseModel):
    perspectives: int = 3
    turns_per_perspective: int = 3
    use_arxiv: bool = True


class DialogueCfg(BaseModel):
    questions_per_segment: int = 3


class FactcheckCfg(BaseModel):
    max_rounds: int = 2


class Dia2Cfg(BaseModel):
    """Dia2 dialogue TTS, run from its own folder (set SYMPOSIUM_DIA2_DIR in .env)."""

    model: str = "nari-labs/Dia2-1B"
    device: str = "cuda"
    cfg: float = 6.0
    temperature: float = 0.8
    top_k: int = 50
    seed: int = 1
    cuda_graph: bool = True  # about 1.45x real time with voice prompts, against 3.3x without
    chunk_seconds: float = 70.0  # plus about 15 s of voice prompts, under Dia2's 120 s limit
    gap_ms: int = 350  # silence between chunks (segment breaks get the segment pause)


class VoicesCfg(BaseModel):
    engine: str = "auto"  # auto (Dia2 when installed, else Kokoro), dia2 or kokoro
    host: str = "af_sarah"
    expert: str = "am_michael"
    lang_code: str = "a"
    sample_rate: int = 24000
    dia2: Dia2Cfg = Dia2Cfg()


class AudioCfg(BaseModel):
    target_lufs: float = -16
    words_per_minute: int = 167
    interrupt_overlap_ms: int = 0  # >0 lets an interruption start before the other line ends


class ModelsCfg(BaseModel):
    chat_models: dict[str, str]
    embedding_model: str
    reranker_model: str
    whisper_model: str
    agents: dict[str, str]
    api_style: dict[str, str] = Field(default_factory=lambda: {"default": "responses"})
    reranker_path: str = "/rerank"

    def model_for(self, agent: str) -> str:
        """API model id used by an agent (falls back to the producer's model)."""
        alias = self.agents.get(agent) or self.agents["producer"]
        return self.chat_models.get(alias, alias)


class Config(BaseModel):
    episode: EpisodeCfg = Field(default_factory=EpisodeCfg)
    research: ResearchCfg = Field(default_factory=ResearchCfg)
    dialogue: DialogueCfg = Field(default_factory=DialogueCfg)
    factcheck: FactcheckCfg = Field(default_factory=FactcheckCfg)
    voices: VoicesCfg = Field(default_factory=VoicesCfg)
    audio: AudioCfg = Field(default_factory=AudioCfg)
    models: ModelsCfg
    system: str = "D"
    fake_llm: bool = False

    @classmethod
    def load(
        cls,
        default: Path | None = None,
        models: Path | None = None,
        **overrides: Any,
    ) -> Config:
        data = yaml.safe_load((default or CONFIG_DIR / "default.yaml").read_text(encoding="utf-8"))
        data["models"] = yaml.safe_load((models or CONFIG_DIR / "models.yaml").read_text(encoding="utf-8"))
        data.update({k: v for k, v in overrides.items() if v is not None})
        return cls.model_validate(data)
