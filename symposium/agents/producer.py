"""Producer: turns the request into an episode brief. (Phase 1 stub: no LLM call; the
supervisor logic lives in symposium/pipeline.py until Phase 4.)"""

from __future__ import annotations

from pathlib import Path

from symposium.agents.base import Meter, path
from symposium.config import Config
from symposium.llm import LLM
from symposium.schemas import Brief, StepResult, write_json


def make_brief(episode_id: str, topic: str, cfg: Config) -> Brief:
    e = cfg.episode
    return Brief(
        episode_id=episode_id,
        topic=topic,
        audience=e.audience,
        style=e.style,
        target_minutes=e.target_minutes,
        segments=e.segments,
        language=e.language,
    )


def run(run_dir: Path, cfg: Config, llm: LLM, *, topic: str = "", episode_id: str = "") -> StepResult:
    meter = Meter(llm)
    brief = make_brief(episode_id or Path(run_dir).name, topic, cfg)
    out = write_json(path(run_dir, "brief"), brief)
    return meter.result([out], Path(run_dir))
