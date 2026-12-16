# Contracts

Schema version: 2

This file and `symposium/schemas.py` describe the same formats and change only together.
Any change bumps `SCHEMA_VERSION`, and gets a line in `docs/DECISIONS.md` and `HANDOFF.md`.
Every model rejects unknown fields, and every agent validates what it reads and writes, so
a broken handoff fails at the boundary instead of somewhere downstream.

## Files in a run folder

`runs/<date>_<topic-slug>_<system>/`

| File | Model | Written by | Read by | Content |
|---|---|---|---|---|
| `brief.json` | `Brief` | Producer | all | Topic, audience, length, style, segment count |
| `notes.jsonl` | `Note` per line | Researcher | Expert, Fact-Checker, Writer | One sourced snippet per line |
| `outline.json` | `Outline` | Researcher | Host, Expert, Writer | Ordered segments with goals and note ids |
| `dialogue_raw.jsonl` | `DialogueTurn` per line | Host and Expert (one dialogue step, turn by turn) | Writer | Unpolished turns per segment |
| `script.jsonl` | `ScriptLine` per line | Writer | Fact-Checker, Voice, Animator | Final lines with speaker, style, sources |
| `factcheck.json` | `FactCheck` | Fact-Checker | Producer, Writer | Verdict per claim and revision requests (latest round) |
| `audio/timings.json` | `Timings` | Voice | Animator, eval | Start and end time of every line, length, loudness |
| `show_notes.md` | Markdown | show notes step | listener | Title, segments with start times, cited sources, fact-check result |
| `manifest.json` | `Manifest` | Producer | eval, `symposium status` | System id, models, config, status of each step, costs |

Each fact-check round is also kept as `factcheck_rounds/round_<n>.json` (same `FactCheck`
model), so evaluation can compare the first and the last round.

Audio files: `audio/lines/<line_id>.wav` (one per line) and `audio/episode.mp3`
(`audio/episode.wav` when ffmpeg is missing).

## Field reference

### `brief.json` (Brief)

| Field | Type | Notes |
|---|---|---|
| `schema_version` | int | 1 |
| `episode_id` | str | Same as the run folder name |
| `topic` | str | Not empty |
| `audience` | `beginner` \| `expert` | |
| `style` | `explainer` \| `debate` | |
| `target_minutes` | float | 0 < x ≤ 60 |
| `segments` | int | 1 to 12 |
| `language` | str | `en` |
| `user_sources` | list[str] | URLs or file paths given by the user |

### `notes.jsonl` (Note)

| Field | Type | Notes |
|---|---|---|
| `note_id` | str | `n001`, `n002`, ... |
| `perspective` | str | Which research perspective asked for it |
| `question` | str | The question that produced the note |
| `text` | str | The sourced snippet |
| `source_url` | str | |
| `source_title` | str | |
| `retrieved_at` | datetime | ISO 8601, UTC |

### `outline.json` (Outline, Segment)

| Field | Type | Notes |
|---|---|---|
| `title` | str | Episode title |
| `hook` | str | Opening hook |
| `segments[]` | list[Segment] | At least one |
| `segments[].seg_id` | str | `s1`, `s2`, ... |
| `segments[].title` | str | |
| `segments[].goal` | str | What the listener should learn |
| `segments[].note_ids` | list[str] | Notes this segment draws on |
| `segments[].takeaway` | str | |

### `dialogue_raw.jsonl` (DialogueTurn)

| Field | Type | Notes |
|---|---|---|
| `seg_id` | str | |
| `turn` | int | From 1 within a segment, in speaking order (host asks, expert answers; the last segment ends with the host's closing line) |
| `speaker` | `host` \| `expert` | |
| `text` | str | |
| `note_ids` | list[str] | Notes the turn relies on (expert) |

### `script.jsonl` (ScriptLine)

| Field | Type | Notes |
|---|---|---|
| `line_id` | str | `L001`, `L002`, ... in speaking order |
| `seg_id` | str | |
| `speaker` | `host` \| `expert` | |
| `text` | str | What is spoken |
| `style` | see vocabulary | Drives pauses and pace |
| `pause_after_ms` | int | 0 to 5000 |
| `note_ids` | list[str] | Hidden citations |
| `delivery` | `turn` \| `interrupt` \| `backchannel` | `turn`: starts after the previous line and its pause. `interrupt`: starts before the previous line (other speaker) ends, which usually ends with "—". `backchannel`: a short reaction ("Mm-hm", "Right") played quietly under the previous line; it does not move the timeline. Added in schema version 2; default `turn`. |

### `factcheck.json` (FactCheck, Claim, RevisionRequest)

| Field | Type | Notes |
|---|---|---|
| `round` | int | 1 for the first check; increases after each revision |
| `passed` | bool | True when no claim is `unsupported` or `contradicted` |
| `support_rate` | float | supported / factual claims (1.0 when there are none) |
| `claims[]` | `line_id`, `claim`, `verdict`, `best_note_id`, `reason` | One per checked line |
| `revision_requests[]` | `line_id`, `instruction` | Lines the Writer must change |

### `audio/timings.json` (Timings, LineTiming)

| Field | Type | Notes |
|---|---|---|
| `sample_rate` | int | 24000 |
| `voices` | dict | `{"host": "af_sarah", "expert": "am_michael", "engine": "dia2"}`; engine is `dia2`, `kokoro` or `tone` |
| `lines[]` | `line_id`, `speaker`, `start_s`, `end_s`, `file` | Times in seconds from the episode start |
| `duration_s` | float or null | Length of the finished episode |
| `loudness_lufs` | float or null | Integrated loudness of the finished episode (target `audio.target_lufs`) |
| `speaker_gain_db` | dict | Gain applied to each voice so both are equally loud |

### `manifest.json` (Manifest, StepRecord)

| Field | Type | Notes |
|---|---|---|
| `schema_version`, `episode_id`, `system`, `topic` | | |
| `fake_llm` | bool | True for offline runs |
| `models` | dict | Model id per agent, plus `tts` |
| `config` | dict | The config used (without model ids) |
| `created_at` | datetime | |
| `status` | step status | `running`, `ok` or `failed` for the whole run |
| `producer_summary` | str | The Producer agent's closing summary of its decisions |
| `steps[]` | StepRecord | `name`, `status`, `started_at`, `finished_at`, `outputs`, `llm_calls`, `tokens_in`, `tokens_out`, `message` |
| `llm_calls`, `tokens_in`, `tokens_out` | int | Totals over the steps |

Step names in order: `brief`, `research`, `dialogue`, `write`, then
`factcheck_1`, `revise_1`, `factcheck_2`, ... while the check fails (at most
`factcheck.max_rounds` revisions), then `voice`, then `show_notes`. The Producer agent may add one
`research_extra_1` step (more notes on a gap) before a revision.

## Fixed vocabularies

- `speaker`: `host`, `expert`
- `style`: `neutral`, `curious`, `excited`, `surprised`, `thoughtful`, `laughing`, `serious`
- `delivery`: `turn`, `interrupt`, `backchannel`
- `verdict`: `supported`, `unsupported`, `contradicted`, `not_factual`
- system ids: `B0`, `B1`, `D`, `A1`, `A2`, `A3`
- step status: `pending`, `running`, `ok`, `retry`, `failed`, `skipped`

## Agent interface

```python
# symposium/agents/<name>.py
def run(run_dir: Path, cfg: Config, llm: LLM) -> StepResult:
    """Read its input files from run_dir, write its output files, return status."""
```

`StepResult`: `status` (`ok`, `retry`, `failed`), `outputs` (paths relative to the run
folder), `llm_calls`, `tokens_in`, `tokens_out`, `message`. The Producer's `run` also takes
`topic` and `episode_id`.

## LLM access

Agents never call the API directly. They call `symposium/llm.py`:

- `llm.text(agent, prompt, system=None, temperature=0.0, fake=...) -> str`
- `llm.json(agent, prompt, schema=Model, fake=...) -> Model`

`agent` picks the model from `configs/models.yaml`. `fake` is the canned answer (a value or
a function) used when the run has `--fake-llm`. Real calls go to the Lehmus Responses API,
are cached in `.cache/llm/` by a hash of the request, retried on network errors and
5xx/429, and re-asked with the error message when the JSON is invalid.
