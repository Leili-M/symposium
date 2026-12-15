# Handoff
Updated: 2026-12-15 16:30 (Europe/Helsinki)
Active phase: 2 Researcher
Last gate passed: Phase 1 (offline episode with all 8 files and MP3; real calls work)
Schema version: 1

Read this first, then docs/PLAN.md, docs/CONTRACTS.md and docs/DECISIONS.md.

## Phase 1 steps
- [x] schemas.py with all eight models and schema_version = 1; docs/CONTRACTS.md matches it
- [x] llm.py with Lehmus client, cache, retries, JSON validation, --fake-llm
- [x] One stub per agent that writes a valid, fake output file
- [x] pipeline.py with the Producer calling the stubs in order, including one fake
      Fact-Checker rejection and retry
- [x] cli.py: `symposium make "topic" [--fake-llm] [--system D]`, `symposium status <run_dir>`,
      `symposium llm-test`
- [x] tests/test_schemas.py, tests/test_llm.py and tests/test_skeleton.py; `make check` runs
      the tests and an offline episode
- [x] Gate 1 confirmed on the laptop (Windows): tests green, fake episode with MP3,
      `symposium llm-test` answers through Lehmus

## Done this session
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
