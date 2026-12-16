"""Episode orchestration: the Producer runs the agents in order, with a review loop between
the Writer and the Fact-Checker. (Phase 1: a fixed sequence; in Phase 4 the Producer
becomes a Microsoft Agent Framework manager agent that calls the same run() functions.)"""

from __future__ import annotations

import re
import traceback
from collections.abc import Callable
from datetime import date
from pathlib import Path

from symposium.agents.base import path
from symposium.agents.host import agent as host
from symposium.agents.producer import agent as producer
from symposium.agents.researcher import agent as researcher
from symposium.agents.writer import agent as writer
from symposium.config import ROOT, Config
from symposium.llm import LLM
from symposium.schemas import Manifest, StepResult, read_json, utcnow, write_json

RUNS_DIR = ROOT / "runs"


def slugify(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:max_len].rstrip("-") or "episode"


def new_run_dir(topic: str, system: str, runs_dir: Path) -> Path:
    base = f"{date.today().isoformat()}_{slugify(topic)}_{system}"
    run_dir = runs_dir / base
    n = 2
    while run_dir.exists():
        run_dir = runs_dir / f"{base}-{n}"
        n += 1
    run_dir.mkdir(parents=True)
    return run_dir


class StepRunner:
    """Runs agent steps and keeps manifest.json up to date."""

    def __init__(self, run_dir: Path, cfg: Config, llm: LLM, manifest: Manifest, log: Callable[[str], None]):
        self.run_dir, self.cfg, self.llm, self.manifest, self.log = run_dir, cfg, llm, manifest, log

    def save(self) -> None:
        self.manifest.llm_calls = sum(s.llm_calls for s in self.manifest.steps)
        self.manifest.tokens_in = sum(s.tokens_in for s in self.manifest.steps)
        self.manifest.tokens_out = sum(s.tokens_out for s in self.manifest.steps)
        write_json(path(self.run_dir, "manifest"), self.manifest)

    def step(self, name: str, fn: Callable[..., StepResult], **kw) -> StepResult:
        rec = self.manifest.step(name)
        rec.status, rec.started_at = "running", utcnow()
        self.save()
        try:
            res = fn(self.run_dir, self.cfg, self.llm, **kw)
        except Exception as e:
            rec.status, rec.finished_at = "failed", utcnow()
            rec.message = f"{type(e).__name__}: {e}"
            self.save()
            raise
        rec.status, rec.finished_at = res.status, utcnow()
        rec.outputs, rec.message = res.outputs, res.message
        rec.llm_calls, rec.tokens_in, rec.tokens_out = res.llm_calls, res.tokens_in, res.tokens_out
        self.save()
        self.log(f"  {name:<14} {res.status}" + (f"  ({res.message})" if res.message else ""))
        return res


def new_manifest(run_dir: Path, topic: str, system: str, cfg: Config) -> Manifest:
    agents = ["producer", "researcher", "outline", "host", "expert", "writer", "factchecker"]
    return Manifest(
        episode_id=run_dir.name,
        system=system,
        topic=topic,
        fake_llm=cfg.fake_llm,
        models={a: ("fake" if cfg.fake_llm else cfg.models.model_for(a)) for a in agents}
        | {"tts": "tone" if cfg.fake_llm else f"kokoro:{cfg.voices.host},{cfg.voices.expert}"},
        config=cfg.model_dump(exclude={"models"}),
        created_at=utcnow(),
    )


def run_partial(
    topic: str,
    *,
    until: str = "research",
    fake_llm: bool = False,
    runs_dir: Path | None = None,
    log: Callable[[str], None] = print,
) -> Path:
    """Run the first steps only: until="research" (brief + research) or
    until="write" (also dialogue and script). Used to check one agent at a time."""
    cfg = Config.load(fake_llm=fake_llm)
    llm = LLM(cfg)
    run_dir = new_run_dir(topic, "D", runs_dir or RUNS_DIR)
    manifest = new_manifest(run_dir, topic, "D", cfg)
    p = StepRunner(run_dir, cfg, llm, manifest, log)
    log(f"{run_dir.name} ({'fake LLM' if cfg.fake_llm else 'Lehmus'})")
    p.step("brief", producer.run, topic=topic, episode_id=run_dir.name)
    p.step("research", researcher.run)
    if until == "write":
        p.step("dialogue", host.run)
        p.step("write", writer.run)
    manifest.status = "ok"
    p.save()
    return run_dir


def research_only(topic: str, **kw) -> Path:
    return run_partial(topic, until="research", **kw)


def make_episode(
    topic: str,
    *,
    system: str = "D",
    fake_llm: bool = False,
    runs_dir: Path | None = None,
    cfg: Config | None = None,
    voice: bool = True,
    log: Callable[[str], None] = print,
) -> Path:
    cfg = cfg or Config.load(system=system, fake_llm=fake_llm)
    if system != "D":
        raise NotImplementedError(f"system {system} arrives in Phase 6; only D runs now")
    llm = LLM(cfg)
    run_dir = new_run_dir(topic, system, runs_dir or RUNS_DIR)
    manifest = new_manifest(run_dir, topic, system, cfg)
    p = StepRunner(run_dir, cfg, llm, manifest, log)
    log(f"Episode {run_dir.name} ({'fake LLM' if cfg.fake_llm else 'Lehmus'})")
    try:
        p.step("brief", producer.run, topic=topic, episode_id=run_dir.name)
        summary = producer.produce(p, topic, voice=voice)
        manifest.producer_summary = summary
        log(f"  producer: {summary}")
        from symposium.tools import shownotes

        p.step("show_notes", shownotes.run)
    except Exception:
        manifest.status = "failed"
        p.save()
        log(traceback.format_exc(limit=3))
        raise
    manifest.status = "ok"
    p.save()
    log(f"Done: {run_dir}")
    return run_dir


def status(run_dir: Path) -> Manifest:
    return read_json(path(run_dir, "manifest"), Manifest)


AGENT_STEPS = {
    "researcher": ("research", "brief.json"),
    "host": ("dialogue", "outline.json"),
    "writer": ("write", "dialogue_raw.jsonl"),
    "factchecker": ("factcheck", "script.jsonl"),
    "voice": ("voice", "script.jsonl"),
}


def rerun_agent(
    agent: str, source: Path, *, fake_llm: bool = False, log: Callable[[str], None] = print
) -> Path:
    """Run one agent again on a copy of an earlier run folder, so the agent can be checked
    on its own against the same inputs. The original folder is not touched."""
    import shutil

    if agent not in AGENT_STEPS:
        raise ValueError(f"unknown agent {agent!r}; choose from {', '.join(AGENT_STEPS)}")
    step, needs = AGENT_STEPS[agent]
    source = Path(source)
    if not (source / needs).exists():
        raise FileNotFoundError(f"{source} has no {needs}, which the {agent} needs")
    n = 1
    while (target := source.with_name(f"{source.name}__{agent}-{n}")).exists():
        n += 1
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("audio"))
    if agent in ("writer", "factchecker"):  # a fresh script or a full first-round check
        (target / "factcheck.json").unlink(missing_ok=True)
        shutil.rmtree(target / "factcheck_rounds", ignore_errors=True)
    cfg = Config.load(fake_llm=fake_llm)
    llm = LLM(cfg)
    manifest = status(target)
    manifest.steps = [x for x in manifest.steps if x.name == "brief"]
    p = StepRunner(target, cfg, llm, manifest, log)
    fn = {
        "researcher": researcher.run,
        "host": host.run,
        "writer": writer.run,
        "factchecker": _factchecker_run,
        "voice": _voice_run,
    }[agent]
    log(f"{agent} on a copy of {source.name} -> {target.name}")
    p.step(step, fn)
    manifest.status = "ok"
    p.save()
    return target


def _factchecker_run(run_dir, cfg, llm):
    from symposium.agents.factchecker import agent as factchecker

    return factchecker.run(run_dir, cfg, llm)


def _voice_run(run_dir, cfg, llm):
    from symposium.agents.voice import agent as voice

    return voice.run(run_dir, cfg, llm)
