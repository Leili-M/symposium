# Handoff
Updated: 2026-12-16 15:45 (Europe/Helsinki)
Active phase: 5 Voice and end-to-end
Last gate passed: Phase 4 (support rate rises after the review loop on 3 topics; at most 2 revisions)
Schema version: 1

Read this first, then docs/PLAN.md, docs/ARCHITECTURE.md, docs/CONTRACTS.md and docs/DECISIONS.md.

## Phase 5 steps
- [x] tools/tts.py (Kokoro per line), tools/audio.py: pauses, join, per-voice levelling,
      loudness to -16 LUFS, peak limiter, MP3
- [x] Voice agent writing audio/episode.mp3 and audio/timings.json (with length and loudness)
- [x] Show notes: show_notes.md with segment titles, start times, cited sources, fact check
- [ ] Gate 5: `symposium make "Black holes"` on the laptop (VPN on), about 8 minutes, listened to

## Done this session
- Phase 4: strict Fact-Checker (every line, claim splitting, per-claim note search, batched
  verdicts, segments in parallel, each round saved in factcheck_rounds/), Writer revision
  that keeps answering the host's question, and the Producer as a Microsoft Agent Framework
  agent with the specialists as tools. Gate 4 passed on the laptop (af38c7d):
  Black holes 73% -> 96% -> 100%, History of coffee 82% -> 98% -> 98%, Large language models
  76% -> 82% -> 97%; 2 revisions each; the agent chose extra research for 2 of 3 topics and
  finished on its own every time. `symposium review "topic" ...` checks Gate 4.
- After Gate 4 (not yet run against Lehmus): parallel fact-check and writer segments, failed
  steps reported to the agent for a retry, revisions see the host question they answer,
  claims may be supported by two notes together.
- Phase 3: Host and Expert talk turn by turn (dialogue step), the Expert searches all notes
  (tools/notes.py: embeddings + reranker), Writer polishes to the target length.
  Gate 3 passed on the laptop: Black holes 1,113 words (103%), History of coffee 1,080
  (100%), Large language models 1,144 (106%); 0 expert lines without sources. The full
  coffee episode is 7 min 43 s. `symposium script "topic" ...` checks Gate 3.
- After Gate 3: the host may not name the expert (a run said "Dr. Chen"), states no facts
  even in the hook, and recaps only what was said; "our current notes" is now caught.
- Phase 2 Researcher (symposium/agents/researcher.py, symposium/tools/search.py): perspective
  discovery from related Wikipedia articles, concurrent question-answer rounds per
  perspective with Wikipedia + arXiv search and the Lehmus reranker, notes = real source
  passages, outline with 4 to 6 notes per segment. `symposium research "topic" ...` checks
  Gate 2. Gate 2 passed on the laptop: Black holes 36 notes / 11 sources, History of coffee
  34 / 13, Large language models 37 / 24; about 1 minute per new topic.
- Uncited passages are kept as notes only with reranker score >= 0.1 (a few weak notes
  showed up otherwise).
- Gate 1 passed on the laptop: 26 tests, fake episode with MP3, and `symposium llm-test`
  answered with Qwen3.8 27B, Gemma4 31B and Muse Glimmer 30B.
- Phase 0 finished (see docs/DECISIONS.md for the Lehmus table and voices).
- Walking skeleton: every agent is a stub in symposium/agents/ with the shared
  `run(run_dir, cfg, llm) -> StepResult` signature. Stubs call `llm.json(..., fake=...)`, so
  in a real run they already make simple LLM calls; only the Researcher's notes stay canned.
- The fake Fact-Checker rejects one line in round 1, the Writer revises it, round 2 passes.
- Voice writes one WAV per line, audio/timings.json and audio/episode.mp3 (beeps offline,
  Kokoro in real runs).

## Next step
- Run Gate 5 on the laptop: `symposium make "Black holes"` (VPN on, laptop on power so it
  does not sleep). Check the printed length (about 8 min) and loudness (about -16 LUFS),
  open show_notes.md, and listen to audio/episode.mp3.
- Then Phase 6 (evaluation): Real-Pod topics, baselines B0/B1, ablations, metrics.

## Open problems
- Part of the support gain can come from deleting content; watch revised answers.
- Fact-checking took 55 to 75% of a run's time before the parallel change; re-measure.
- The Producer agent needs `default_options={"store": False}`, or Lehmus returns 501 after
  tool calls (done).
- When the notes do not cover a host question, the expert now says it goes beyond the
  episode; extra research does not always find the missing point.
- Windows Modern Standby drops the VPN mid-run; keep the laptop on power during runs.
- GPT OSS 120B and Gemma4 26B MoE return 404 "not found or not ready" on Lehmus. Re-run
  `python scripts/check_lehmus.py` later.
- `make` is not installed on Windows by default; use the commands below directly.
- Lehmus only works on the university VPN (OpenVPN Connect must show Connected).

## Commands
- python -m pytest -q                                   # tests
- symposium make "Black holes" --fake-llm               # offline episode in runs/
- symposium make "Black holes"                          # real episode: MP3 + show notes (VPN)
- symposium review "Large language models"              # real run without audio, support per round
- symposium status runs/<folder>                        # step table of a run
- symposium llm-test                                    # one real call (VPN)
- python scripts/check_lehmus.py                        # Lehmus pass/fail table (VPN)
- make check                                            # tests + offline episode (if make exists)
