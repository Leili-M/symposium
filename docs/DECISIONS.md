# Decisions

Short dated log of design choices and why. Newest at the bottom.

## 2026-12-15

- **Project name** Symposium (formerly DuoCast). Package and CLI are both `symposium`.
- **Python 3.11 or 3.12.** Kokoro does not support 3.13, and pydub needs `audioop`,
  which 3.13 removed.
- **check_lehmus.py uses plain HTTP (httpx)** rather than the agent framework, so it can
  test the Responses API and Chat Completions side by side and show which one each model
  supports for tool calling.
- **Lehmus model ids** in `configs/models.yaml` are the names from the proposal until the
  server's own ids are confirmed with `python scripts/check_lehmus.py --list`.
- **Generated audio is not committed** (`samples/*.wav` is git-ignored); sample episodes go
  out as release files later.

- **Voices: host `af_sarah`, expert `am_michael`** (Kokoro, American English), picked by
  ear from the audition samples. One female and one male voice keeps the speakers easy to
  tell apart. On the laptop CPU the real-time factor is 0.19 (49.7 s of audio in 9.5 s),
  so an 8-minute episode renders in about 1.5 minutes and no GPU is needed.

## Pending (Gate 0)

- Lehmus check results: which models pass tool calling, and through which API.
  Paste the table printed by `scripts/check_lehmus.py` here.
