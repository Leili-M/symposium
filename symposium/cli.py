"""Command line: symposium make | status | llm-test | version."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from symposium import SCHEMA_VERSION, __version__

app = typer.Typer(help="Symposium: turn a topic into a sourced two-host podcast.", no_args_is_help=True)


@app.command()
def make(
    topic: str = typer.Argument("Black holes", help="What the episode is about"),
    fake_llm: bool = typer.Option(False, "--fake-llm", help="Offline run with canned answers"),
    system: str = typer.Option("D", "--system", help="B0, B1, D, A1, A2 or A3"),
    runs_dir: Path = typer.Option(None, "--runs-dir", help="Where run folders go (default: runs/)"),
) -> None:
    """Make an episode about TOPIC."""
    from symposium.pipeline import make_episode

    try:
        make_episode(topic, system=system, fake_llm=fake_llm, runs_dir=runs_dir)
    except Exception as e:  # the pipeline already printed the traceback
        typer.echo(f"Failed: {type(e).__name__}: {e}", err=True)
        raise typer.Exit(code=1) from e


@app.command()
def research(
    topics: list[str] = typer.Argument(..., help="One or more topics"),
    fake_llm: bool = typer.Option(False, "--fake-llm", help="Offline run with made-up sources"),
    runs_dir: Path = typer.Option(None, "--runs-dir", help="Where run folders go (default: runs/)"),
) -> None:
    """Run only the Researcher for each topic and check it against Gate 2."""
    from symposium.pipeline import research_only
    from symposium.schemas import Note, Outline, read_json, read_jsonl

    all_ok = True
    for topic in topics:
        run_dir = research_only(topic, fake_llm=fake_llm, runs_dir=runs_dir)
        notes = read_jsonl(run_dir / "notes.jsonl", Note)
        outline = read_json(run_dir / "outline.json", Outline)
        urls_ok = all(n.source_url.startswith("https://") for n in notes)
        segs_ok = all(len(s.note_ids) >= 2 for s in outline.segments)
        ok = len(notes) >= 25 and urls_ok and segs_ok
        all_ok &= ok
        persp = sorted({n.perspective for n in notes})
        typer.echo(
            f"{'PASS' if ok else 'FAIL'}  {topic}: {len(notes)} notes, "
            f"{len({n.source_url for n in notes})} sources, perspectives: {', '.join(persp)}; "
            f"segments: {[len(s.note_ids) for s in outline.segments]}  -> {run_dir}"
        )
    if not all_ok:
        raise typer.Exit(code=1)


@app.command()
def script(
    topics: list[str] = typer.Argument(..., help="One or more topics"),
    fake_llm: bool = typer.Option(False, "--fake-llm", help="Offline run with canned answers"),
    runs_dir: Path = typer.Option(None, "--runs-dir", help="Where run folders go (default: runs/)"),
) -> None:
    """Research, dialogue and script only (no fact-check, no audio); checks Gate 3."""
    from symposium.config import Config
    from symposium.pipeline import run_partial
    from symposium.schemas import Brief, ScriptLine, read_json, read_jsonl

    wpm = Config.load().audio.words_per_minute
    all_ok = True
    for topic in topics:
        run_dir = run_partial(topic, until="write", fake_llm=fake_llm, runs_dir=runs_dir)
        brief = read_json(run_dir / "brief.json", Brief)
        lines = read_jsonl(run_dir / "script.jsonl", ScriptLine)
        n_words = sum(len(x.text.split()) for x in lines)
        target = brief.target_minutes * wpm
        ratio = n_words / target
        no_ids = [x.line_id for x in lines if x.speaker == "expert" and not x.note_ids]
        ok = 0.8 <= ratio <= 1.2
        all_ok &= ok
        typer.echo(
            f"{'PASS' if ok else 'FAIL'}  {topic}: {len(lines)} lines, {n_words} words "
            f"({ratio:.0%} of {target:.0f}), expert lines without sources: {no_ids or 'none'}  -> {run_dir}"
        )
    if not all_ok:
        raise typer.Exit(code=1)


@app.command()
def status(run_dir: Path = typer.Argument(..., help="A folder under runs/")) -> None:
    """Show the status of every step of a run."""
    from symposium.pipeline import status as read_status

    m = read_status(run_dir)
    typer.echo(f"{m.episode_id}  system {m.system}  status {m.status}  fake_llm={m.fake_llm}")
    typer.echo(f"LLM calls {m.llm_calls}, tokens in {m.tokens_in}, out {m.tokens_out}")
    for s in m.steps:
        secs = (s.finished_at - s.started_at).total_seconds() if s.started_at and s.finished_at else 0
        typer.echo(f"  {s.name:<14} {s.status:<8} {secs:6.1f} s  calls {s.llm_calls:<3} {s.message}")


@app.command("llm-test")
def llm_test(
    agent: str = typer.Option("producer", help="Agent whose model to use (see configs/models.yaml)"),
) -> None:
    """One real JSON call through llm.py (needs VPN and .env)."""
    from pydantic import BaseModel

    from symposium.config import Config
    from symposium.llm import LLM

    class Reply(BaseModel):
        topic: str
        segments: int

    cfg = Config.load()
    llm = LLM(cfg, use_cache=False)
    typer.echo(f"Model for {agent}: {llm.model_for(agent)}")
    reply = llm.json(
        agent,
        'Plan a podcast about black holes with 4 segments. JSON shape: {"topic": str, "segments": int}',
        schema=Reply,
    )
    typer.echo(json.dumps(reply.model_dump()))
    typer.echo(f"OK: {llm.usage.calls} call(s), tokens in {llm.usage.tokens_in}, out {llm.usage.tokens_out}")


@app.command()
def version() -> None:
    """Print the package and schema version."""
    typer.echo(f"symposium {__version__} (schema version {SCHEMA_VERSION})")


if __name__ == "__main__":
    app()
