# Symposium implementation plan and handoff guide

Plan date: 2026-12-15. Deadline: 2026-12-22.

## How to use this plan

Symposium is built in 9 phases, each ending in a checkable gate, and every phase talks to the others only through fixed file formats defined in this document. Before any agent logic is written, Phase 1 builds a "walking skeleton": the whole pipeline runs end to end with fake data, so later phases only replace one stub at a time and never break the connections.

Three rules keep the work transferable to a new session at any moment:

1. **Contracts are frozen.** The formats in *Fixed contracts* change only by editing `docs/CONTRACTS.md` and `symposium/schemas.py` together, bumping the schema version, and noting it in the handoff file.
2. **Every session ends with a handoff update.** `HANDOFF.md` says which phase is active, what was done, what is next, and anything broken.
3. **A phase is done only when its gate passes**, meaning its tests are green and the end-to-end command still runs.

The design reasons behind this plan are in the project proposal.

## Phases at a glance

The core is finished at Gate 5 on 18 December; Phases 6 and 7 turn it into results and a report, and Phase 8 runs only if time is left.

| Phase | Name | Dates | Gate |
|---|---|---|---|
| 0 | Setup and connectivity | Dec 15 | `check_lehmus.py` table recorded; two voices picked |
| 1 | Contracts and walking skeleton | Dec 15 to 16 | `symposium make "Black holes" --fake-llm` makes all 8 files and an MP3 |
| 2 | Researcher | Dec 16 | 25+ sourced notes and an outline for 3 topics |
| 3 | Dialogue agents | Dec 17 | Full script for 3 topics within ±20% of target length |
| 4 | Fact-Checker and Producer | Dec 18 (morning) | Support rate rises after the loop; loop ends within 2 rounds |
| 5 | Voice and end-to-end | Dec 18 (afternoon) | Real 8-minute MP3 with show notes (minimum submittable system) |
| 6 | Evaluation | Dec 19 to 20 | All tables and figures from saved runs, no VPN needed (freeze) |
| 7 | Report and submission | Dec 21 to 22 | Fresh clone runs; zip submitted |
| 8 | Stretch | after Gate 6 | Each item merged only if `make check` stays green |

Phase 1 is what makes handoff safe: after it, every later phase replaces one stub inside a pipeline that already runs.

## Handoff protocol

A new session needs only the repository: four files at known paths tell it the goal, the rules, the current state and the formats.

| File | What it holds | Who updates it, and when |
|---|---|---|
| `HANDOFF.md` | Current phase, last gate passed, what was done in the last session, the exact next step, open problems, commands to run | Every session, last thing before stopping |
| `docs/PLAN.md` | This plan: phases, steps, gates | Only when the plan changes |
| `docs/CONTRACTS.md` | The data formats and agent interface, with schema version | Only together with `symposium/schemas.py` |
| `docs/DECISIONS.md` | Short dated log of design choices and why (model picked, format changed, step dropped) | Whenever a choice is made |

**HANDOFF.md template**

```markdown
# Handoff
Updated: 2026-12-16 18:00 (Europe/Helsinki)
Active phase: 3 Dialogue agents
Last gate passed: Phase 2 (research notes for 3 test topics)
Schema version: 1

## Done this session
- Host agent writes host lines for each outline segment

## Next step
- Expert agent: answer from notes only (symposium/agents/expert/)

## Open problems
- Qwen3.8-27B sometimes returns invalid JSON; retry wrapper added in llm.py

## Commands
- make check        # tests + skeleton run
- symposium make "Black holes" --fake-llm   # offline smoke run
```

## Repository layout

One file per agent and one folder per episode run; an agent reads and writes only the files its contract names.

```text
symposium/
├── HANDOFF.md              # read first
├── README.md
├── Makefile                # make setup | check | demo | eval
├── pyproject.toml
├── .env.example            # LEHMUS_API_KEY=, LEHMUS_BASE_URL=  (real .env is git-ignored)
├── configs/
│   ├── models.yaml         # which Lehmus model id each agent uses
│   └── default.yaml        # length, perspectives, rounds, voices
├── docs/
│   ├── PLAN.md  CONTRACTS.md  DECISIONS.md
│   └── report/             # figures and tables for the final report
├── symposium/
│   ├── schemas.py          # pydantic models = the contracts
│   ├── llm.py              # Lehmus client, retries, JSON repair, cache, --fake-llm
│   ├── cache.py            # disk cache keyed by hash of request
│   ├── tools/              # search.py, notes.py, tts.py, audio.py, lipsync.py
│   ├── agents/             # one folder per agent: producer/ researcher/ host/ expert/
│   │                       # writer/ factchecker/ voice/ (agent.py, prompts.py, README.md)
│   ├── pipeline.py         # orchestration (Microsoft Agent Framework)
│   └── cli.py              # symposium make | eval | status
├── baselines/              # b0_single_prompt.py, b1_prompt_with_sources.py
├── eval/                   # topics.csv (Real-Pod), text_metrics.py, judge.py,
│                           # grounding.py, speech_metrics.py, aggregate.py
├── tests/                  # test_schemas.py, test_skeleton.py, one test per agent
└── runs/                   # git-ignored outputs, one folder per episode
    └── 2026-12-18_black-holes_D/
        ├── manifest.json   brief.json   notes.jsonl   outline.json
        ├── dialogue_raw.jsonl   script.jsonl   factcheck.json
        └── audio/  episode.mp3  timings.json  (video/ episode.mp4)
```

## Fixed contracts (schema version 1)

Eight files connect the agents; each is a pydantic model in `symposium/schemas.py`, and every agent validates what it reads and writes, so a broken handoff fails loudly at the boundary instead of silently downstream.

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

**Formats (one example each)**

```json
// brief.json
{"schema_version": 1, "episode_id": "2026-12-18_black-holes_D", "topic": "Black holes",
 "audience": "beginner", "style": "explainer", "target_minutes": 8, "segments": 4,
 "language": "en", "user_sources": []}

// notes.jsonl  (one object per line)
{"note_id": "n017", "perspective": "astrophysicist", "question": "How do black holes form?",
 "text": "Stellar black holes form when a massive star collapses...",
 "source_url": "https://en.wikipedia.org/wiki/Black_hole", "source_title": "Black hole",
 "retrieved_at": "2026-12-18T10:02:00Z"}

// outline.json
{"title": "Where light can't escape", "hook": "...",
 "segments": [{"seg_id": "s1", "title": "What is a black hole?", "goal": "...",
               "note_ids": ["n001", "n004"], "takeaway": "..."}]}

// dialogue_raw.jsonl
{"seg_id": "s1", "turn": 3, "speaker": "expert", "text": "...", "note_ids": ["n004"]}

// script.jsonl
{"line_id": "L012", "seg_id": "s1", "speaker": "host", "text": "Wait, so nothing gets out?",
 "style": "surprised", "pause_after_ms": 300, "note_ids": []}

// factcheck.json
{"round": 1, "passed": false, "support_rate": 0.86,
 "claims": [{"line_id": "L020", "claim": "...", "verdict": "unsupported",
             "best_note_id": "n017", "reason": "..."}],
 "revision_requests": [{"line_id": "L020", "instruction": "Remove or source the mass figure"}]}

// audio/timings.json
{"sample_rate": 24000, "voices": {"host": "af_heart", "expert": "am_michael"},
 "lines": [{"line_id": "L012", "speaker": "host", "start_s": 61.20, "end_s": 63.05,
            "file": "audio/lines/L012.wav"}]}
```

**Fixed vocabularies.** `speaker` is `host` or `expert`. `style` is one of `neutral, curious, excited, surprised, thoughtful, laughing, serious`. `verdict` is `supported, unsupported, contradicted, not_factual`. System ids are `B0, B1, D, A1, A2, A3`. Voice names above are examples; the real two are fixed in `configs/default.yaml` in Phase 0.

**Agent interface.** Every agent is one module exposing the same signature, so the orchestrator, tests and baselines treat them alike:

```python
# symposium/agents/<name>.py
def run(run_dir: Path, cfg: Config, llm: LLM) -> StepResult:
    """Read its input files from run_dir, write its output files, return status."""
```

`StepResult` holds `status` (`ok`, `retry`, `failed`), output paths, LLM calls and tokens used. The Microsoft Agent Framework layer wraps each `run` as a tool of the Producer, so swapping a stub for a real agent never touches the orchestration code.

**LLM rule.** Agents never call the API directly; they call `llm.py`, which adds the base URL and key from `.env`, caching, retries, JSON validation and a `--fake-llm` mode that returns canned answers for offline tests.

## Phases, steps and gates

Each phase lists its steps as tasks to tick, then its gate. Tick steps here or in `HANDOFF.md`; a new session starts at the first unticked step of the active phase.

### Phase 0: Setup and connectivity (Dec 15)

- [x] Create the public GitHub repo `symposium` with the description "Multi-agent AI system that researches any topic and turns it into a fact-checked, two-host podcast with cited sources and natural voices.", MIT licence, the layout above, `.gitignore` with `.env` and `runs/`
- [x] `pyproject.toml` with agent-framework-openai, pydantic, httpx, typer, kokoro, soundfile, pydub, pyloudnorm, pytest
- [x] Install `espeak-ng` and `ffmpeg`
- [x] `.env` with the Lehmus key and base URL; `.env.example` without the key
- [x] `scripts/check_lehmus.py`: plain call, tool call, JSON output per chat model; embedding, reranker and Whisper endpoints; prints a pass/fail table
- [x] Kokoro: render 30 s of two voices, measure real-time factor, pick the two voices
- [x] Write `HANDOFF.md`, copy this plan to `docs/PLAN.md`

**Gate 0:** `python scripts/check_lehmus.py` shows which models pass tool calling (recorded in `DECISIONS.md`), and `samples/voices.wav` plays two distinct voices.

### Phase 1: Contracts and walking skeleton (Dec 15 to 16)

- [x] `schemas.py` with all eight models and `schema_version = 1`; `docs/CONTRACTS.md` matches it
- [x] `llm.py` with Lehmus client, cache, retries, JSON validation, `--fake-llm`
- [x] One stub per agent that writes a valid, fake output file
- [x] `pipeline.py` with the Producer calling the stubs in order, including one fake Fact-Checker rejection and retry
- [x] `cli.py`: `symposium make "topic" [--fake-llm] [--system D]` and `symposium status <run_dir>`
- [x] `tests/test_schemas.py` and `tests/test_skeleton.py`; `make check` runs both

**Gate 1:** `symposium make "Black holes" --fake-llm` creates a run folder with all eight files and a short MP3 of stub lines, and `make check` is green. From here on, every phase must keep this command working.

### Phase 2: Researcher (Dec 16)

- [x] `tools/search.py`: Wikipedia search and page sections, arXiv search; cached
- [x] Perspective discovery (3 to 5 perspectives from related articles)
- [x] Question-answer rounds per perspective, run concurrently, writing `notes.jsonl`
- [x] Outline generation writing `outline.json` with note ids per segment
- [x] `tests/test_researcher.py` on a cached topic

**Gate 2:** for 3 test topics, at least 25 notes each with valid source URLs, and an outline whose every segment cites at least 2 notes.

### Phase 3: Dialogue agents (Dec 17)

- [x] `tools/notes.py`: embedding index over notes plus reranker search
- [x] Host agent: opening, questions, transitions, recap per segment
- [x] Expert agent: answers only from notes, records note ids, says "we don't know" otherwise
- [x] Writer agent: merges into `script.jsonl`, adds styles and pauses, hits the target length (about 150 words per minute)
- [x] Tests that every expert line with a fact has note ids

**Gate 3:** a full script for 3 topics, within ±20% of target length, valid against the schema.

### Phase 4: Fact-Checker and Producer (Dec 18, morning)

- [x] Claim splitting, best-note search, verdict per claim, `factcheck.json`
- [x] Writer revision mode that edits only the flagged lines
- [x] Producer as a Microsoft Agent Framework manager agent: decides re-research, revision or accept; at most 2 revision rounds
- [x] `manifest.json` with costs and step status

**Gate 4:** on 3 topics, support rate after the loop is higher than before it, and the loop always ends within 2 rounds.

### Phase 5: Voice and end-to-end (Dec 18, afternoon)

- [x] `tools/tts.py` (Kokoro per line), `tools/audio.py` (pauses, join, loudness to about −16 LUFS, MP3)
- [x] Voice agent writing `audio/episode.mp3` and `audio/timings.json`
- [x] Show notes: Markdown with segment titles and the source list
- [x] `make demo` runs a real episode end to end (`symposium make "Black holes"`)
- [x] Natural dialogue: spontaneous Writer and the Dia2 two-speaker voice engine (Kokoro as fallback)
- [ ] Owner listens to the full Dia2 episode (Gate 5)

**Gate 5:** `symposium make "Black holes"` (real LLMs, on VPN) produces a listenable MP3 of about 8 minutes with show notes. This is the minimum submittable system.

### Phase 6: Evaluation (Dec 17 to 20)

- [ ] `eval/topics.csv` from Real-Pod (51 topics, 17 categories)
- [ ] Baselines B0 and B1 writing the same `script.jsonl` format
- [ ] Ablations A1 (no perspectives), A2 (no Fact-Checker), A3 (one agent for both speakers) as config flags
- [ ] Batch runner with resume: `symposium eval --systems B0,B1,D,A2 --topics all`
- [ ] Text metrics (PodEval): Distinct-2, MATTR, semantic diversity, information density
- [ ] Pairwise LLM judge in both orders; our own ratings on 30 pairs
- [ ] Grounding rate with an independent judge prompt; hand check of 50 claims
- [ ] Speech metrics on 17 voiced episodes: WER, DNSMOS, speaker timbre difference, loudness
- [ ] `eval/aggregate.py` writes all tables and figures to `docs/report/`

**Gate 6 (freeze, end of Dec 20):** every table and figure for the report is generated from saved runs by one command, with no VPN needed.

### Phase 7: Report and submission (Dec 21 to 22)

- [ ] Final report in the course template, from `docs/report/`
- [ ] Agents table in the course pptx, from the proposal's agent table
- [ ] README: what it is, demo audio, install, run, results table, citations
- [ ] Fresh-clone test: clone, `make setup`, `make check`, `symposium make --fake-llm`
- [ ] Zip with report, pptx and the repo link

**Gate 7:** a fresh clone runs without errors, and the zip is submitted.

### Phase 8: Stretch (only after Gate 6)

- [x] Animated web player (`web/player/`, `symposium site`): two original cartoon hosts whose mouths follow the audio, script with sources; runs in the browser, no video render (replaces the Rhubarb/MP4 Animator below)
- [ ] Public page for finished episodes (GitHub Pages or a free server; owner to choose)
- [ ] Django web app (owner's request): topic form, live progress from `manifest.json`, episode page with player, script synced to `audio/timings.json` with clickable sources, show notes and fact-check result, and a library of episodes. Generation needs Lehmus (university VPN), so the public deployment serves finished episodes, and new episodes are made where the VPN is available.
- [ ] Animator: two character images with 6 mouth shapes each, Rhubarb Lip Sync per speaker, frames assembled with ffmpeg into `video/episode.mp4`
- [ ] Persian episode with another open TTS model (product, not graded)

**Gate 8:** each stretch item is merged only if `make check` stays green.

## Starting a new session

Paste this, with the repository link, when handing the work to a session that has no context:

```text
You are continuing the Symposium project: a multi-agent system that turns a topic into a
sourced, natural-sounding two-person podcast (University of Oulu AI Engineering final
project, deadline 22 December 2026). Repository: https://github.com/Leili-M/symposium

Before doing anything:
1. Read HANDOFF.md, then docs/PLAN.md, docs/ARCHITECTURE.md, docs/CONTRACTS.md and
   docs/DECISIONS.md.
2. Run `python -m pytest -q` and `symposium make "Black holes" --fake-llm`, and tell me
   if either fails.
3. Tell me in two sentences which phase is active and what the next step is, and list the
   open decisions from HANDOFF.md.

Rules:
- Everything in the repository is in English: code, comments, docs, commit messages.
- Commit messages are short and natural, describing the change; no phase or gate numbers.
- Do not change any file format in docs/CONTRACTS.md or symposium/schemas.py unless I agree;
  if a change is needed, bump SCHEMA_VERSION and update both files and DECISIONS.md.
- Agents call the language models only through symposium/llm.py. Never print or commit
  .env, the API key, voice recordings, runs/ or site/.
- Real runs need the university VPN and happen on my Windows laptop; the GPU voice engine
  (Dia2) is there too. Keep `symposium make --fake-llm` and the tests working offline.
- Log every decision and every measured result in docs/DECISIONS.md, and finish every
  session by updating HANDOFF.md (done, next steps, open problems, open decisions).
```
