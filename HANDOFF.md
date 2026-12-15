# Handoff
Updated: 2026-12-15 16:00 (Europe/Helsinki)
Active phase: 1 Contracts and walking skeleton
Last gate passed: Phase 0 (Lehmus check recorded, two voices picked)
Schema version: 1 (draft)

Read this first, then docs/PLAN.md, docs/CONTRACTS.md and docs/DECISIONS.md.

## Phase 1 steps
- [ ] schemas.py with all eight models and schema_version = 1; docs/CONTRACTS.md matches it
- [ ] llm.py with Lehmus client, cache, retries, JSON validation, --fake-llm
- [ ] One stub per agent that writes a valid, fake output file
- [ ] pipeline.py with the Producer calling the stubs in order, including one fake
      Fact-Checker rejection and retry
- [ ] cli.py: `symposium make "topic" [--fake-llm] [--system D]` and `symposium status <run_dir>`
- [ ] tests/test_schemas.py and tests/test_skeleton.py; `make check` runs both

## Done this session
- Repository scaffold, configs, Makefile, README and docs.
- scripts/check_lehmus.py and scripts/voice_test.py, both run on the laptop.
- Voices: host af_sarah, expert am_michael; Kokoro real-time factor 0.19 on CPU.
- Lehmus: 5 of 7 chat models pass plain, tool and JSON checks on both APIs; embedding,
  reranker (/v1/rerank) and Whisper work. Results in docs/DECISIONS.md.
- configs/models.yaml: real API ids; Qwen3.8 27B for most agents, Gemma4 31B for the
  fact-checker, Muse Glimmer 30B as judge.

## Next step
- Start Phase 1 with symposium/schemas.py, following the formats in docs/PLAN.md.

## Open problems
- GPT OSS 120B (`azsydsttjnlbfjbgqnwd`) and Gemma4 26B MoE return 404 "not found or not
  ready". Re-run `python scripts/check_lehmus.py` later; if GPT OSS is back, decide whether
  to switch the producer, writer and judge to it.
- Lehmus only works on the university VPN (OpenVPN Connect must show Connected).

## Commands
- make setup        # install
- make check        # tests
- make lehmus       # Lehmus pass/fail table (VPN)
- make voices       # Kokoro two-voice sample
