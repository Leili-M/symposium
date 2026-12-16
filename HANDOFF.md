# Handoff
Updated: 2026-12-16 20:50 (Europe/Helsinki)
Active phase: 5 Voice and end-to-end (closing) and the web player
Last gate passed: Phase 4 (support rate rises after the review loop on 3 topics; at most 2 revisions)
Schema version: 2 (`ScriptLine.delivery` added)
Deadline: 22 December 2026 (report docx, agents pptx table, public GitHub link)

Read this first, then docs/PLAN.md, docs/ARCHITECTURE.md, docs/CONTRACTS.md and
docs/DECISIONS.md (a dated log of every decision and every test run with its numbers).

## Where things stand

The full system works end to end with real models: research, dialogue, script, fact
check with revisions, natural two-speaker audio, show notes and an animated web player.

| Part | State |
|---|---|
| Research, dialogue, script, fact check, Producer (Phases 1 to 4) | done, gates passed |
| Loudness -16 LUFS with true-peak limiter, show notes | done, measured on the laptop |
| Natural dialogue: spontaneous Writer + Dia2 voice engine | done; first full Dia2 episode was rendering at handoff time |
| One folder per agent, single-agent reruns, README refresh | done |
| Animated web player + `symposium site` | done (checked with a fake episode in a headless browser) |
| Public hosting | waiting for the owner's choice (see Open decisions) |
| Django app | planned, after evaluation |
| Phase 6 evaluation | not started |
| Phase 7 report, pptx, fresh-clone test | not started |

## Next steps, in order
1. Gate 5 with Dia2 on the laptop: `symposium make "Black holes"` (VPN on, laptop on
   power). Check the printed length (about 8 min) and loudness (about -16 LUFS), listen,
   then `symposium site` and `python -m http.server -d site` to see it in the player
   (mouths must move with the right speaker). Ask the owner how it sounds.
2. Public page: after the owner chooses, publish `site/` (GitHub Pages from a `gh-pages`
   branch or `docs/`-style folder, or Django on Render). Only finished episodes go online;
   new episodes need the university VPN and a GPU, so they are made on the laptop.
3. Phase 6 evaluation (see docs/PLAN.md). Report grounding from an independent full
   fact check of the final script (`symposium agent factchecker <run>`), not from the
   loop's last round: on one run the loop said 98.5% and the independent check 92%.
   Voicing 17 episodes with Dia2 takes hours; plan for that or voice short excerpts.
4. Phase 7: report in the course template, agents table in the course pptx, README with
   results and a demo, fresh-clone test.
5. Django app (owner's request): topic form, live progress from manifest.json, the same
   player, library of episodes. Runs locally where VPN and GPU are available.
6. Optional: the owner's own voice as a Dia2 voice prompt (needs their 20 to 30 s
   recording, kept outside the repo), speech-recognition check of Dia2 audio with
   Lehmus whisper-large-v3.

## Open decisions (owner)
- Public hosting: GitHub Pages plus Django on the laptop (recommended), or Django on a
  free server such as Render (the owner signs up and deploys; it still only shows
  finished episodes).
- Own voice: one speaker or both; recording not yet provided.

## Done this session (16 Dec), most recent first
- Animated web player (`web/player/`): two original cartoon hosts (SVG) facing each other
  at microphones; the speaker's mouth follows the audio level (Web Audio analyser), with
  head movement and blinking; the script scrolls along with a source number on every
  factual line; fact check, sources and show notes beside it. `symposium site` exports
  finished runs into `site/` (git-ignored) for any static host.
- Dia2 voice engine (`symposium/tools/dialogue_tts.py`, `scripts/dia2_render.py`): the
  owner compared the same minute in Kokoro and Dia2 and preferred Dia2 with Kokoro voice
  prompts. Dia2 renders about 70 s of conversation per call (its limit is 120 s with the
  prompts), a new chunk at every segment; line times come from its word times. Runs in its
  own environment (Python 3.13, CUDA PyTorch) named by SYMPOSIUM_DIA2_DIR in .env;
  `voices.engine: auto` falls back to Kokoro when it is not installed. CUDA graphs on
  (about 1.45x real time on the laptop's RTX 3050 4 GB).
- Writer writes unscripted-sounding speech: thinking openers before harder questions
  ("Hmm... good question"), '...' pauses (sent to Dia2 as 0.3 s breaks), a few uh/um,
  self-corrections, the host thinking aloud, very uneven line lengths, backchannels and
  interruptions on lines cut off with a dash; long expert lines are split with a short
  backchannel; a segment that reads like prose is asked for again. Facts unchanged.
- Kokoro attempts (overlapping interruptions, quiet backchannels, style-based speed) did
  not sound natural to the owner; overlaps are off by default (`audio.interrupt_overlap_ms: 0`).
- Loudness: per-voice levelling, gain found by bisection, true-peak limiter at -2 dBTP;
  MP3s measure about -16.4 LUFS. Speaking rate set to 160 wpm (trimmed TTS padding).
- One folder per agent: `symposium/agents/<name>/agent.py, prompts.py, README.md`;
  `symposium agent <name> <run>` reruns one agent on a copy of a run (the Fact-Checker
  and Writer start from scratch on the copy).
- Fact-Checker also checks facts a host question takes for granted; revisions see a fresh
  search over all notes (so extra-research notes are used); host replies are adjusted
  when the expert line before them changes; lines that mention "notes"/"sources" on air
  are reworded; a failed last check is retried and otherwise fails the run.
- Orchestration pattern documented in docs/ARCHITECTURE.md: supervisor orchestration
  (Producer) with sequential stages and concurrent per-segment workers, plus Reflection
  (Writer and Fact-Checker) as an agent design pattern. Group chat and Magentic are not
  claimed.

## Earlier phases (details in docs/DECISIONS.md)
- Phase 4 gate (af38c7d): Black holes 73% -> 96% -> 100%, History of coffee 82% -> 98% ->
  98%, Large language models 76% -> 82% -> 97%; the Producer chose extra research for 2
  of 3 topics. Later reruns of LLMs: 70% -> 95% -> 100%.
- Phase 3 gate: scripts within 6% of the target length, no expert line without a source.
- Phase 2 gate: 34 to 37 notes from 11 to 24 sources per topic, about 1 minute per topic.
- Phases 0 and 1: Lehmus model table, voices chosen, walking skeleton with fake LLM.

## The laptop (where real runs happen)
- Windows, repo at C:\Users\LeiliM\Documents\symposium, `.venv` with Python 3.12.
- `.env` (git-ignored) holds LEHMUS_API_KEY, LEHMUS_BASE_URL and
  SYMPOSIUM_DIA2_DIR=C:\Users\LeiliM\Documents\dia2. Never print or commit it.
- Dia2 in C:\Users\LeiliM\Documents\dia2 (9.4 GB, Python 3.13 env in `.venv`, weights in
  `.hf`), outside the repo.
- Lehmus needs the university VPN (OpenVPN Connect). Windows Modern Standby drops the VPN
  mid-run, so keep the laptop on power with the lid open during runs.
- Only one place commits to `main`; the laptop pulls, runs and reports.

## Open problems
- Two lines of one episode can contradict each other (the Fact-Checker judges lines one
  by one); the Writer can still repeat a point or let the expert ask and answer its own
  question.
- The loop's final support rate is optimistic (see Next steps 3).
- Dia2 can mispronounce or skip words; no automatic check yet.
- When the notes do not cover a host question, the expert says it goes beyond the
  episode; extra research does not always find the missing point.
- GPT OSS 120B and Gemma4 26B MoE return 404 on Lehmus; re-run `python scripts/check_lehmus.py`.
- `make` is not installed on Windows by default; use the commands below.

## Commands
- python -m pytest -q                                   # 72 offline tests
- symposium make "Black holes" --fake-llm               # offline episode in runs/
- symposium make "Black holes"                          # real episode: MP3, script, show notes (VPN)
- symposium review "Large language models"              # real run without audio, support per round
- symposium agent factchecker runs/<folder>             # one agent again on a copy of a run
- symposium status runs/<folder>                        # step table of a run
- symposium site                                        # website with the animated player in site/
- python -m http.server -d site                         # preview it at http://localhost:8000
- symposium llm-test                                    # one real call (VPN)
- python scripts/check_lehmus.py                        # Lehmus pass/fail table (VPN)
