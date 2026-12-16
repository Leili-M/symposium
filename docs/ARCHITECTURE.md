# Architecture and orchestration pattern

Symposium uses **supervisor orchestration**: a Producer agent calls specialist agents as
tools and decides the next step from their results. Inside that loop the stages run in
sequence, segments are processed concurrently, and the Writer and the Fact-Checker form a
reflection loop. The terms follow AI Engineering 2026, Lecture 4 (agent design patterns
and multi-agent orchestration patterns) and the Microsoft guide to AI agent
orchestration patterns.

## Overview

```mermaid
flowchart TD
    U([Topic]) --> P{{Producer<br/>supervisor agent}}
    P -- run_research --> R[Researcher]
    P -- add_research --> R
    R -->|notes + outline| D
    P -- write_dialogue --> D[Host ⇄ Expert<br/>turn-taking]
    D -->|dialogue| W[Writer]
    P -- write_script --> W
    P -- check_facts --> F[Fact-Checker]
    W -->|script| F
    F -->|revision requests| P
    P -- revise_script --> W
    P -- render_audio --> V[Voice]
    V --> O([MP3, script, show notes])
    R -. tools .-> T1[(Wikipedia, arXiv)]
    R -. tools .-> T2[(embeddings, reranker)]
    V -. tool .-> T3[(Kokoro TTS)]
```

## Which pattern, where

| Pattern (Lecture 4) | Where it is used | Code |
|---|---|---|
| **Supervisor / hierarchical** (main pattern) | The Producer is a Microsoft Agent Framework agent with seven tools (`run_research`, `add_research`, `write_dialogue`, `write_script`, `check_facts`, `revise_script`, `render_audio`). After each result the model chooses the next tool: after a failed fact check it can revise the script, research a gap first, or accept it. In the Gate 4 runs it added research for two of three topics and not for the third. | `symposium/agents/producer/` |
| Sequential (inside the supervisor) | Each stage builds on the previous one: research, then dialogue, then script, then fact check, then audio. The tools refuse calls out of order. | `EpisodeTools._need` |
| Concurrent (inside the supervisor) | The Writer writes the four segments in parallel, and the Fact-Checker checks them in parallel. Fact checking fell from 404 s to 139 s for one episode. | `agents/writer/` (`write_script`), `agents/factchecker/` (`run`) |
| Reflection (agent design pattern) | The Writer's script is checked claim by claim by the Fact-Checker, on a different model, and the flagged lines go back to the Writer. At most two rounds. | `agents/factchecker/`, `agents/writer/` (`revise`) |
| Tool use (agent design pattern) | The Producer calls its seven tools; the Researcher calls Wikipedia, arXiv, embeddings and the reranker; the Voice agent calls the TTS. | `symposium/tools/` |

The Host and the Expert build the dialogue turn by turn (the Host asks, the Expert
answers from the notes). This is a fixed two-agent exchange inside the dialogue stage,
not a separate orchestration pattern.

## Code layout

Every agent has its own folder with its code, its prompts and a README that gives its
role, model, inputs, outputs and the tools it calls. Shared tools live in
`symposium/tools/`, the file formats in `symposium/schemas.py`, and the step runner in
`symposium/pipeline.py`.

```text
symposium/
  agents/
    producer/      agent.py  prompts.py  README.md   supervisor, brief, the seven tools
    researcher/    agent.py              README.md   perspectives, research, outline
    host/          agent.py  prompts.py  README.md   questions and links, drives the dialogue
    expert/        agent.py  prompts.py  README.md   answers from the notes
    writer/        agent.py  prompts.py  README.md   spoken script, revisions
    factchecker/   agent.py  prompts.py  README.md   claims and verdicts
    voice/         agent.py              README.md   TTS, timeline, loudness, MP3
    base.py                                          helpers shared by the agents
  tools/           search.py notes.py tts.py audio.py shownotes.py
  llm.py           the only place that calls the language models
  pipeline.py      step runner, episode run, single-agent reruns
  schemas.py       the contracts between agents
  cli.py           the `symposium` command
```

Any agent except the Producer can be run on its own against the inputs of an earlier
run, without touching that run: `symposium agent writer runs/<folder>` copies the folder
and runs only the Writer on the copy.

## Agents

| Agent | Model (Lehmus) | Role | Tools it calls |
|---|---|---|---|
| Producer | Qwen3.8 27B | Writes the brief, plans and calls the other agents, accepts the script | the seven episode tools |
| Researcher | Qwen3.8 27B | Perspectives, question-and-answer research, outline (STORM) | Wikipedia search, arXiv search, embeddings, reranker |
| Host | Qwen3.8 27B | Asks the listener's questions and links segments | the Expert |
| Expert | Qwen3.8 27B | Answers from the sourced notes | note search (embeddings, reranker) |
| Writer | Qwen3.8 27B | Turns the dialogue into a timed script, applies revisions | note search |
| Fact-Checker | Gemma4 31B | Extracts claims and judges each against the notes | note search |
| Voice | Kokoro-82M (local) | Renders each line, joins them with pauses, exports MP3 | TTS, ffmpeg |

The Fact-Checker uses a different model family from the Writer, so the system does not
grade its own work.

## Design considerations

These follow the considerations and pitfalls listed in Lecture 4.

- **Task dependencies.** Stages depend on each other, so the top level is sequential and
  guarded. Segments do not depend on each other, so writing and checking run
  concurrently per segment.
- **Error propagation.** A mistake in research or dialogue would flow into the script.
  The Fact-Checker catches it at the end and the Producer can go back to research.
- **Shared state.** Agents share files on disk (`notes.jsonl`, `outline.json`,
  `script.jsonl`, `factcheck.json`) with fixed schemas, not long conversation histories.
  Concurrent workers each write their own segment and results are merged afterwards.
- **Cost and loops.** The tools cap revisions at two and extra research at one, so the
  supervisor cannot loop forever. LLM calls are cached on disk.
- **Debugging.** Every step, its timing, the models used and the Producer's summary are
  recorded in `manifest.json`; every fact-check round is kept in `factcheck_rounds/`.
- **Over-engineering risk.** The evaluation compares the system with a single-agent
  baseline and with versions that leave out the Fact-Checker or the research step, to
  check that each agent earns its place.
- **Fallback.** If the supervisor stops early or the server fails, the remaining steps
  run in the fixed order, so a run always finishes. Offline runs (`--fake-llm`) use the
  fixed order.
