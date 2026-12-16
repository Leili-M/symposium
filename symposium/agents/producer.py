"""Producer: the supervisor agent that runs an episode.

It writes the brief, then, as a Microsoft Agent Framework agent, decides which specialist
to call next through tools: research, extra research on a gap, dialogue, script, fact
check, revision and audio. The tools enforce the order and the limits (at most
`factcheck.max_rounds` revisions and one extra research round), so the agent decides what
to do but cannot skip a step or loop forever. In --fake-llm runs the same tools are called
in a fixed order, without the agent.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from symposium.agents.base import Meter, path
from symposium.config import Config
from symposium.llm import LLM, load_env
from symposium.schemas import Brief, FactCheck, StepResult, read_json, write_json

if TYPE_CHECKING:  # pragma: no cover
    from symposium.pipeline import StepRunner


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
    """Write brief.json."""
    meter = Meter(llm)
    brief = make_brief(episode_id or Path(run_dir).name, topic, cfg)
    out = write_json(path(run_dir, "brief"), brief)
    return meter.result([out], Path(run_dir))


INSTRUCTIONS = """You are the Producer of Symposium, a podcast made by a team of agents.
Your job is to deliver a well-sourced episode about the topic in the brief. Use your tools:

1. run_research: the Researcher gathers sourced notes and an outline.
2. write_dialogue: the Host and the Expert talk through the outline.
3. write_script: the Writer turns the dialogue into the final script.
4. check_facts: the Fact-Checker checks every claim against the notes.
5. If the check fails, read which claims failed. If several failed claims have no note
   on their subject, call add_research once with a short focus describing that gap, then
   revise_script; otherwise call revise_script directly. Then call check_facts again.
   You may revise at most {max_rounds} times; after that, accept the script as it is.
6. render_audio when the script passed or the revision limit is reached.
7. Finish with a two-sentence summary of what you decided and why.

Call one tool at a time and read its result before deciding the next step."""


def _safe(fn: Callable[..., str]) -> Callable[..., str]:
    """Turn a failed step into a message the agent can act on (for example, retry)."""
    import functools

    @functools.wraps(fn)
    def wrapper(*args, **kwargs) -> str:
        try:
            return fn(*args, **kwargs)
        except Exception as e:  # noqa: BLE001 - reported to the agent, recorded in the manifest
            return f"{fn.__name__} failed ({type(e).__name__}: {str(e)[:300]}). You may call it again."

    return wrapper


class EpisodeTools:
    """The Producer's tools. Each one runs a specialist agent as a recorded step."""

    def __init__(self, runner: StepRunner, voice: bool = True):
        self.r = runner
        self.cfg = runner.cfg
        self.voice = voice
        self.done: set[str] = set()
        self.revisions = 0
        self.checks = 0
        self.extra_research = 0
        self.decisions: list[str] = []

    # helpers -------------------------------------------------------------------------

    def _need(self, *steps: str) -> str | None:
        missing = [s for s in steps if s not in self.done]
        return f"Not yet: call {missing[0]} first." if missing else None

    def _factcheck(self) -> FactCheck | None:
        p = path(self.r.run_dir, "factcheck")
        return read_json(p, FactCheck) if p.exists() else None

    # tools ---------------------------------------------------------------------------

    def run_research(self) -> str:
        """Research the topic: discover perspectives, gather sourced notes, build the outline."""
        if "run_research" in self.done:
            return "Research is already done."
        res = self.r.step("research", _researcher().run)
        self.done.add("run_research")
        return f"Research {res.status}: {res.message}"

    def add_research(self, focus: str) -> str:
        """Research one more angle that the notes do not cover yet, e.g. 'coffee in Venice'.
        Adds notes; use before revise_script when failed claims have no notes. Once per episode."""
        if err := self._need("run_research"):
            return err
        if self.extra_research >= 1:
            return "Extra research was already done once; revise or accept instead."
        res = self.r.step(f"research_extra_{self.extra_research + 1}", _researcher().run_extra, focus=focus)
        self.extra_research += 1
        self.decisions.append(f"extra research on '{focus}'")
        return f"Extra research {res.status}: {res.message}"

    def write_dialogue(self) -> str:
        """Let the Host and the Expert talk through the outline, turn by turn."""
        if err := self._need("run_research"):
            return err
        if "write_dialogue" in self.done:
            return "The dialogue is already written."
        res = self.r.step("dialogue", _host().run)
        self.done.add("write_dialogue")
        return f"Dialogue {res.status}: {res.message}"

    def write_script(self) -> str:
        """Turn the dialogue into the final spoken script at the target length."""
        if err := self._need("write_dialogue"):
            return err
        if "write_script" in self.done:
            return "The script is already written; use revise_script to change it."
        res = self.r.step("write", _writer().run)
        self.done.add("write_script")
        return f"Script {res.status}: {res.message}"

    def check_facts(self) -> str:
        """Check every claim in the script against the notes. Returns the support rate and
        the failed claims."""
        if err := self._need("write_script"):
            return err
        if self.checks > self.revisions:
            return "The script has not changed since the last check; revise it or accept it."
        res = self.r.step(f"factcheck_{self.checks + 1}", _factchecker().run)
        self.checks += 1
        self.done.add("check_facts")
        fc = self._factcheck()
        if fc is None:
            return f"Fact check {res.status}: {res.message}"
        if fc.passed:
            return f"PASSED. Support rate {fc.support_rate:.0%} over {len(fc.claims)} claims."
        failed = [c for c in fc.claims if c.verdict != "supported"][:12]
        lines = "\n".join(f"- {c.line_id} {c.verdict}: {c.claim} ({c.reason})" for c in failed)
        left = self.cfg.factcheck.max_rounds - self.revisions
        return (
            f"FAILED. Support rate {fc.support_rate:.0%} over {len(fc.claims)} claims; "
            f"{len(fc.revision_requests)} line(s) flagged. Revisions left: {left}.\n{lines}"
        )

    def revise_script(self) -> str:
        """Ask the Writer to fix only the lines the Fact-Checker flagged."""
        if err := self._need("check_facts"):
            return err
        fc = self._factcheck()
        if fc is None or fc.passed:
            return "Nothing to revise: the last check passed."
        if self.revisions >= self.cfg.factcheck.max_rounds:
            return "Revision limit reached: accept the script and render the audio."
        if self.revisions >= self.checks:
            return "Check the facts again before another revision."
        res = self.r.step(f"revise_{self.revisions + 1}", _writer().run)
        self.revisions += 1
        self.decisions.append(f"revision {self.revisions}")
        return f"Revision {res.status}: {res.message}"

    def render_audio(self) -> str:
        """Render the accepted script with two voices and export the episode MP3."""
        if err := self._need("check_facts"):
            return err
        fc = self._factcheck()
        if (
            fc
            and not fc.passed
            and self.revisions < self.cfg.factcheck.max_rounds
            and self.checks <= self.revisions
        ):
            return "Check the revised script before rendering."
        if "render_audio" in self.done:
            return "Audio is already rendered."
        self.done.add("render_audio")
        if not self.voice:
            return "Audio is switched off for this run; the episode is complete."
        res = self.r.step("voice", _voice().run)
        return f"Audio {res.status}: {res.message}"

    def all(self) -> list[Callable[..., str]]:
        return [
            _safe(f)
            for f in (
                self.run_research,
                self.add_research,
                self.write_dialogue,
                self.write_script,
                self.check_facts,
                self.revise_script,
                self.render_audio,
            )
        ]

    # fixed order (offline runs, and finishing whatever the agent left undone) ----------

    def finish_fixed(self) -> None:
        if "run_research" not in self.done:
            self.run_research()
        if "write_dialogue" not in self.done:
            self.write_dialogue()
        if "write_script" not in self.done:
            self.write_script()
        if "check_facts" not in self.done:
            self.check_facts()
        while True:
            fc = self._factcheck()
            if fc is None or fc.passed or self.revisions >= self.cfg.factcheck.max_rounds:
                break
            if self.revisions < self.checks:
                self.revise_script()
            self.check_facts()
        if self.revisions and self.checks <= self.revisions:
            # The last revision was never checked (for example the check failed on a lost
            # connection): check it now, and let a second failure fail the run.
            self.check_facts()
        if "render_audio" not in self.done:
            self.render_audio()


# Lazy imports keep the agent modules independent of each other.
def _researcher():
    from symposium.agents import researcher

    return researcher


def _host():
    from symposium.agents import host

    return host


def _writer():
    from symposium.agents import writer

    return writer


def _factchecker():
    from symposium.agents import factchecker

    return factchecker


def _voice():
    from symposium.agents import voice

    return voice


def build_agent(cfg: Config, tools: EpisodeTools, async_client=None):
    """The Producer as a Microsoft Agent Framework agent on the Lehmus Responses API."""
    from agent_framework import Agent
    from agent_framework.openai import OpenAIChatClient

    load_env()
    client = OpenAIChatClient(
        model=cfg.models.model_for("producer"),
        api_key=os.environ.get("LEHMUS_API_KEY", "unused") if async_client is None else None,
        base_url=os.environ.get("LEHMUS_BASE_URL") if async_client is None else None,
        async_client=async_client,
        # Lehmus: some models reject the "system" role, and responses are not stored
        # (previous_response_id gives 501), hence "developer" and store=False.
        instruction_role="developer",
        function_invocation_configuration={"max_iterations": 30, "allow_concurrent_invocation": False},
    )
    return Agent(
        client,
        INSTRUCTIONS.format(max_rounds=cfg.factcheck.max_rounds),
        name="producer",
        description="Plans the episode and decides which specialist agent works next.",
        tools=tools.all(),
        default_options={"store": False, "temperature": 0.0, "allow_multiple_tool_calls": False},
    )


def produce(runner: StepRunner, topic: str, voice: bool = True, async_client=None) -> str:
    """Run the episode after the brief. Returns the Producer's closing summary."""
    tools = EpisodeTools(runner, voice=voice)
    if runner.cfg.fake_llm:
        tools.finish_fixed()
        return "Fixed order (offline run)."
    agent = build_agent(runner.cfg, tools, async_client=async_client)
    brief = read_json(path(runner.run_dir, "brief"), Brief)
    task = (
        f"Produce the episode. Brief: topic '{brief.topic}', {brief.target_minutes:g} minutes, "
        f"{brief.segments} segments, {brief.audience} audience, {brief.style} style."
    )
    summary = ""
    try:
        response = asyncio.run(agent.run(task))
        texts = [m.text for m in getattr(response, "messages", []) if getattr(m, "text", "")]
        summary = (texts[-1] if texts else response.text or "").strip()
    except Exception as e:  # noqa: BLE001 - the fixed order below finishes the episode
        summary = f"Producer agent stopped ({type(e).__name__}: {e})"
    if not tools.done >= {"run_research", "write_dialogue", "write_script", "check_facts", "render_audio"}:
        runner.log("  producer agent left steps undone; finishing them in order")
        summary += " Remaining steps finished in fixed order."
        tools.finish_fixed()
    if tools.decisions:
        summary += f" Decisions: {', '.join(tools.decisions)}."
    return summary
