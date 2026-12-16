"""Static website: the animated episode player plus finished episodes, ready for GitHub
Pages or any static host. No server code; the player reads the files below.

    site/
      index.html player.js player.css      from web/player/
      episodes/index.json                  list of episodes
      episodes/<run>/episode.json          title, lines with times and citations, sources
      episodes/<run>/episode.mp3
      episodes/<run>/show_notes.md
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from symposium.agents.base import path
from symposium.schemas import (
    Brief,
    FactCheck,
    Manifest,
    Note,
    Outline,
    ScriptLine,
    Timings,
    read_json,
    read_jsonl,
)

ROOT = Path(__file__).resolve().parents[2]
PLAYER = ROOT / "web" / "player"


def episode_data(run_dir: Path) -> dict:
    """Everything the player needs about one run, in one JSON object."""
    run_dir = Path(run_dir)
    brief = read_json(path(run_dir, "brief"), Brief)
    outline = read_json(path(run_dir, "outline"), Outline)
    lines = read_jsonl(path(run_dir, "script"), ScriptLine)
    notes = {n.note_id: n for n in read_jsonl(path(run_dir, "notes"), Note)}
    timings = read_json(path(run_dir, "timings"), Timings)
    check_path = path(run_dir, "factcheck")
    check = read_json(check_path, FactCheck) if check_path.exists() else None
    titles = {s.seg_id: s.title for s in outline.segments}
    times = {t.line_id: t for t in timings.lines}

    sources: list[dict] = []
    number: dict[str, int] = {}
    out_lines = []
    for line in lines:
        cites = []
        for nid in line.note_ids:
            note = notes.get(nid)
            if note is None:
                continue
            if note.source_url not in number:
                number[note.source_url] = len(sources) + 1
                sources.append(
                    {"n": number[note.source_url], "title": note.source_title, "url": note.source_url}
                )
            if number[note.source_url] not in cites:
                cites.append(number[note.source_url])
        t = times.get(line.line_id)
        out_lines.append(
            {
                "id": line.line_id,
                "seg_title": titles.get(line.seg_id, ""),
                "speaker": line.speaker,
                "delivery": line.delivery,
                "text": line.text,
                "start": t.start_s if t else 0.0,
                "end": t.end_s if t else 0.0,
                "cites": cites,
            }
        )
    return {
        "id": run_dir.name,
        "title": outline.title,
        "hook": outline.hook,
        "topic": brief.topic,
        "duration_s": timings.duration_s,
        "loudness_lufs": timings.loudness_lufs,
        "engine": timings.voices.get("engine", "kokoro"),
        "support_rate": check.support_rate if check else None,
        "claims": len(check.claims) if check else 0,
        "rounds": check.round if check else 0,
        "audio": "episode.mp3",
        "lines": out_lines,
        "sources": sources,
    }


def ready(run_dir: Path, allow_fake: bool = False) -> bool:
    run_dir = Path(run_dir)
    if not (run_dir / "audio" / "episode.mp3").exists() or not path(run_dir, "timings").exists():
        return False
    try:
        m = read_json(path(run_dir, "manifest"), Manifest)
        return m.status == "ok" and (allow_fake or not m.fake_llm)
    except Exception:
        return False


def build(run_dirs: list[Path], out: Path, allow_fake: bool = False) -> Path:
    """Copy the player and the given runs into OUT. Runs without audio, failed runs and
    test runs made without a real model are skipped. Episodes from an earlier build are
    removed, so OUT holds exactly the runs given."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(out / "episodes", ignore_errors=True)
    for f in PLAYER.iterdir():
        if f.is_file():
            shutil.copy2(f, out / f.name)
    (out / ".nojekyll").write_text("", encoding="utf-8")  # serve files as they are on Pages
    listing = []
    for run in run_dirs:
        if not ready(run, allow_fake):
            continue
        data = episode_data(run)
        target = out / "episodes" / run.name
        target.mkdir(parents=True, exist_ok=True)
        shutil.copy2(run / "audio" / "episode.mp3", target / "episode.mp3")
        notes = path(run, "show_notes")
        if notes.exists():
            shutil.copy2(notes, target / "show_notes.md")
        (target / "episode.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        listing.append({k: data[k] for k in ("id", "title", "topic", "duration_s", "support_rate")})
    index = out / "episodes" / "index.json"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text(json.dumps({"episodes": listing}, ensure_ascii=False, indent=1), encoding="utf-8")
    return out
