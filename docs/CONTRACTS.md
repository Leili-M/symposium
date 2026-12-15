# Contracts

Schema version: 1 (draft, frozen in Phase 1)

This file and `symposium/schemas.py` describe the same formats and change only together.
Any change bumps the schema version and gets a line in `docs/DECISIONS.md` and `HANDOFF.md`.

Status: stub. The full field-by-field description is written in Phase 1, from the
*Fixed contracts* section of `docs/PLAN.md`, at the same time as `schemas.py`.

## Files

| File | Written by | Read by | Content |
|---|---|---|---|
| `brief.json` | Producer | all | Topic, audience, length, style, segment count |
| `notes.jsonl` | Researcher | Expert, Fact-Checker | One sourced snippet per line |
| `outline.json` | Researcher | Host, Writer | Ordered segments with goals and note ids |
| `dialogue_raw.jsonl` | Host, Expert | Writer | Unpolished turns per segment |
| `script.jsonl` | Writer | Fact-Checker, Voice, Animator | Final lines with speaker, style, sources |
| `factcheck.json` | Fact-Checker | Producer, Writer | Verdict per claim and revision requests |
| `audio/timings.json` | Voice | Animator, eval | Start and end time of every line |
| `manifest.json` | Producer | eval, `symposium status` | System id, models, config, status of each step, costs |

## Fixed vocabularies

- `speaker`: `host`, `expert`
- `style`: `neutral`, `curious`, `excited`, `surprised`, `thoughtful`, `laughing`, `serious`
- `verdict`: `supported`, `unsupported`, `contradicted`, `not_factual`
- system ids: `B0`, `B1`, `D`, `A1`, `A2`, `A3`

## Agent interface

```python
# symposium/agents/<name>.py
def run(run_dir: Path, cfg: Config, llm: LLM) -> StepResult:
    """Read its input files from run_dir, write its output files, return status."""
```

`StepResult`: `status` (`ok`, `retry`, `failed`), output paths, LLM calls, tokens used.
