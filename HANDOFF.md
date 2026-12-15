# Handoff
Updated: 2026-12-15 15:45 (Europe/Helsinki)
Active phase: 0 Setup and connectivity
Last gate passed: none
Schema version: 1 (draft)

Read this first, then docs/PLAN.md, docs/CONTRACTS.md and docs/DECISIONS.md.

## Phase 0 steps
- [x] Repo with MIT licence, layout, .gitignore (.env, runs/)
- [x] pyproject.toml with the planned dependencies
- [x] Install espeak-ng and ffmpeg on the laptop
- [x] .env.example (the real .env with the key is local only)
- [x] scripts/check_lehmus.py written; not yet run against the server
- [x] Kokoro voice test run: host af_sarah, expert am_michael, RTF 0.19
- [x] HANDOFF.md, docs/PLAN.md, docs/DECISIONS.md, docs/CONTRACTS.md (stub)

## Done this session
- Voice test passed on the laptop; voices fixed in configs/default.yaml.
- Created the repository scaffold, configs, Makefile, README and docs.
- check_lehmus.py: lists server models, then per chat model tests a plain call, a tool
  call and JSON output through both the Responses API and Chat Completions; then the
  embedding, reranker and Whisper endpoints. Prints a table and saves .cache/check_lehmus.json.
- voice_test.py: renders a ~30 s two-voice dialogue to samples/voices.wav and prints the
  real-time factor; `--audition` renders one sentence per candidate voice.

## Next step
- On the laptop, with VPN on and .env filled in:
  1. `make setup`
  2. `python scripts/check_lehmus.py --list`, fix ids in configs/models.yaml if needed
  3. `python scripts/check_lehmus.py`, paste the table into docs/DECISIONS.md
- When Gate 0 passes: start Phase 1 (schemas.py, llm.py, stubs, pipeline, cli, tests).

## Open problems
- Model ids and base URL are set from the course page; the check confirms them.
- Reranker endpoint path is unknown; the check tries /v1/rerank, /rerank and /v2/rerank.

## Commands
- make setup        # install
- make check        # tests
- make lehmus       # Lehmus pass/fail table (VPN)
- make voices       # Kokoro two-voice sample
