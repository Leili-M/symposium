"""Command line: symposium make | review | research | script | agent | status | llm-test | version."""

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
        run_dir = make_episode(topic, system=system, fake_llm=fake_llm, runs_dir=runs_dir)
    except Exception as e:  # the pipeline already printed the traceback
        typer.echo(f"Failed: {type(e).__name__}: {e}", err=True)
        raise typer.Exit(code=1) from e
    _episode_summary(run_dir)


def _episode_summary(run_dir: Path) -> None:
    """What Gate 5 asks for: length, loudness, final support rate and where the files are."""
    from symposium.schemas import FactCheck, Timings, read_json

    t_path, f_path = run_dir / "audio" / "timings.json", run_dir / "factcheck.json"
    if t_path.exists():
        t = read_json(t_path, Timings)
        m, s = divmod(round(t.duration_s or 0), 60)
        typer.echo(f"Length {m}:{s:02d}, loudness {t.loudness_lufs} LUFS, voice gain {t.speaker_gain_db}")
    if f_path.exists():
        fc = read_json(f_path, FactCheck)
        typer.echo(f"Fact check round {fc.round}: {fc.support_rate:.0%} of {len(fc.claims)} claims supported")
    for name in ("audio/episode.mp3", "audio/episode.wav", "show_notes.md", "script.jsonl"):
        if (run_dir / name).exists():
            typer.echo(f"  {run_dir / name}")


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
def review(
    topics: list[str] = typer.Argument(..., help="One or more topics"),
    fake_llm: bool = typer.Option(False, "--fake-llm", help="Offline run with canned answers"),
    runs_dir: Path = typer.Option(None, "--runs-dir", help="Where run folders go (default: runs/)"),
) -> None:
    """Full episode without audio, run by the Producer agent; checks Gate 4."""
    import re

    from symposium.pipeline import make_episode
    from symposium.pipeline import status as read_status

    all_ok = True
    for topic in topics:
        run_dir = make_episode(topic, fake_llm=fake_llm, runs_dir=runs_dir, voice=False)
        m = read_status(run_dir)
        checks = [s for s in m.steps if s.name.startswith("factcheck_")]
        found = [re.search(r"support ([0-9.]+)", s.message or "") for s in checks]
        rates = [float(x.group(1)) for x in found if x]
        revisions = sum(s.name.startswith("revise_") for s in m.steps)
        improved = len(rates) < 2 or rates[-1] > rates[0] or rates[0] == 1.0
        last_checked = bool(checks) and checks[-1].status != "failed"
        ok = m.status == "ok" and last_checked and revisions <= 2 and improved
        all_ok &= ok
        typer.echo(
            f"{'PASS' if ok else 'FAIL'}  {topic}: support {' -> '.join(f'{r:.0%}' for r in rates)}, "
            f"{revisions} revision(s), {m.llm_calls} LLM calls  -> {run_dir}"
        )
        typer.echo(f"      producer: {m.producer_summary}")
    if not all_ok:
        raise typer.Exit(code=1)


@app.command()
def agent(
    name: str = typer.Argument(..., help="researcher, host, writer, factchecker or voice"),
    run_dir: Path = typer.Argument(..., help="An earlier run folder to take the inputs from"),
    fake_llm: bool = typer.Option(False, "--fake-llm", help="Offline run with canned answers"),
) -> None:
    """Run one agent again on a copy of RUN_DIR, to check that agent on its own."""
    from symposium.pipeline import rerun_agent

    try:
        target = rerun_agent(name, run_dir, fake_llm=fake_llm)
    except (ValueError, FileNotFoundError) as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(code=1) from e
    typer.echo(f"Done: {target}")


@app.command()
def site(
    runs: list[Path] = typer.Argument(None, help="Run folders to publish"),
    out: Path = typer.Option(Path("site"), "--out", help="Where to write the website"),
    every: bool = typer.Option(False, "--all", help="Publish every finished run under runs/"),
) -> None:
    """Build the static website (animated player + episodes) for GitHub Pages."""
    from symposium.pipeline import RUNS_DIR
    from symposium.tools import site as website

    if runs:
        chosen = list(runs)
    elif every:
        chosen = sorted(p for p in RUNS_DIR.iterdir() if p.is_dir()) if RUNS_DIR.exists() else []
    else:
        typer.echo("Name the run folders to publish, or pass --all.")
        raise typer.Exit(1)
    target = website.build(chosen, out)
    count = len(list((target / "episodes").glob("*/episode.json")))
    typer.echo(f"Website with {count} episode(s) in {target}. Preview: python -m http.server -d {target}")


@app.command()
def status(run_dir: Path = typer.Argument(..., help="A folder under runs/")) -> None:
    """Show the status of every step of a run."""
    from symposium.pipeline import status as read_status

    m = read_status(run_dir)
    typer.echo(f"{m.episode_id}  system {m.system}  status {m.status}  fake_llm={m.fake_llm}")
    typer.echo(f"LLM calls {m.llm_calls}, tokens in {m.tokens_in}, out {m.tokens_out}")
    if m.producer_summary:
        typer.echo(f"Producer: {m.producer_summary}")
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
