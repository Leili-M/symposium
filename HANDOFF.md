# Handoff
Updated: 2026-12-16 01:45 (Europe/Helsinki)
Active phase: 4 Fact-Checker and Producer
Last gate passed: Phase 3 (full scripts for 3 topics within ±20% of target length)
Schema version: 1

Read this first, then docs/PLAN.md, docs/CONTRACTS.md and docs/DECISIONS.md.

## Phase 4 steps
- [ ] Fact-Checker: check every line (host lines too: the host once stated an unsupported
      "world's most traded crop"); split lines into claims; best note via the note index;
      strict verdicts (a Venice answer cited an Ottoman-cities note and still passed);
      "we don't know" lines are not_factual and stay out of the support rate
- [ ] Writer revision mode edits only the flagged lines (exists; check it with real models)
- [ ] Producer as a Microsoft Agent Framework manager agent (store=False in default_options,
      or Lehmus returns 501): decides re-research, revision or accept; at most 2 rounds
- [ ] manifest.json with costs and step status (exists)

## Done this session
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
- Phase 2, Researcher: symposium/tools/search.py (Wikipedia search and sections, arXiv
  search, cached), perspective discovery, question-answer rounds writing notes.jsonl, and
  the outline. Replace stub_notes() in symposium/agents/researcher.py.

## Open problems
- When the Producer becomes an Agent Framework agent (Phase 4), pass
  `default_options={"store": False}` to the agent too, or Lehmus returns 501 after tool calls.
- First real episode (Qwen/Gemma + Kokoro) ran without errors: 21 LLM calls, 2 min 36 s of
  audio, about 2.5 min wall time. With stub notes the expert mostly says the notes do not
  cover the question, which is expected until Phase 2.
- Fact-Checker counts "we don't know" lines as supported (support rate 1.0 with no real
  claims). Such lines must be `not_factual` and left out of the rate (fix in Phase 4).
- The expert says "The provided notes..." on air; it should say naturally that this is
  not known (fix in Phase 3 prompts).
- GPT OSS 120B and Gemma4 26B MoE return 404 "not found or not ready" on Lehmus. Re-run
  `python scripts/check_lehmus.py` later.
- `make` is not installed on Windows by default; use the commands below directly.
- Lehmus only works on the university VPN (OpenVPN Connect must show Connected).

## Commands
- python -m pytest -q                                   # tests
- symposium make "Black holes" --fake-llm               # offline episode in runs/
- symposium status runs/<folder>                        # step table of a run
- symposium llm-test                                    # one real call (VPN)
- python scripts/check_lehmus.py                        # Lehmus pass/fail table (VPN)
- make check                                            # tests + offline episode (if make exists)
