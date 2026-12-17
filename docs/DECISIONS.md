# Decisions

Short dated log of design choices and why. Newest at the bottom.

## 2026-12-15

- **Project name** Symposium (formerly DuoCast). Package and CLI are both `symposium`.
- **Python 3.11 or 3.12.** Kokoro does not support 3.13, and pydub needs `audioop`,
  which 3.13 removed.
- **check_lehmus.py uses plain HTTP (httpx)** rather than the agent framework, so it can
  test the Responses API and Chat Completions side by side and show which one each model
  supports for tool calling.
- **Lehmus model ids** in `configs/models.yaml` come from the course page; most are opaque
  ids, so the readable name is kept as a comment next to each one.
- **Generated audio is not committed** (`samples/*.wav` is git-ignored); sample episodes go
  out as release files later.

- **Voices: host `af_sarah`, expert `am_michael`** (Kokoro, American English), picked by
  ear from the audition samples. One female and one male voice keeps the speakers easy to
  tell apart. On the laptop CPU the real-time factor is 0.19 (49.7 s of audio in 9.5 s),
  so an 8-minute episode renders in about 1.5 minutes and no GPU is needed.

- **Lehmus check (VPN, 15:55 Helsinki time).** Key and base URL work. Results:

  | Model | API id | responses_plain | chat_plain | responses_tool | chat_tool | json_output |
  |---|---|---|---|---|---|---|
  | Qwen3.8 27B | `Qwen3.8-27B` | pass | pass | pass | pass | pass |
  | Qwen3.8 Flash Next | `Qwen3.8-Flash-Next-NVFP4` | pass | pass | pass | pass | pass |
  | Gemma4 31B | `jwwqblcgkizlhxjjbkcp` | pass | pass | pass | pass | pass |
  | Qwen3.6 35B A3B | `ctraxdkjuwfrlivzrhgt` | pass | pass | pass | pass | pass |
  | Muse Glimmer 30B | `Muse-Glimmer-30B-NVFP4` | pass | pass | pass | pass | pass |
  | GPT OSS 120B | `azsydsttjnlbfjbgqnwd` | FAIL | FAIL | FAIL | FAIL | FAIL |
  | Gemma4 26B MoE | `wnofibsjlomanbprgbdp` | FAIL | FAIL | FAIL | FAIL | FAIL |

  | Endpoint | API id | Result |
  |---|---|---|
  | embedding | `sxnzyzvwqxurdogkfxoe` | pass (1024 dimensions) |
  | reranker | `pvjblnljiwsqweinzshz` | pass (`/v1/rerank`) |
  | whisper | `whisper-large-v3` | pass (transcribed samples/voices.wav) |

  Both failing models answer `404 model not found or not ready`, a server-side state that
  may be temporary. `/v1/models` lists only the five working chat models.
- **Use the Responses API** for agents (Microsoft Agent Framework `OpenAIChatClient`):
  every working model supports tool calls and JSON output through it. Chat Completions
  stays as the fallback.
- **Model assignment while GPT OSS 120B is down:** Qwen3.8 27B for producer, researcher,
  outline, host, expert and writer (fast, about 0.2 to 0.5 s per short request);
  Gemma4 31B for the fact-checker, so a different model checks the writer's text;
  Muse Glimmer 30B as the evaluation judge, so the judge is independent of the system.
  All baselines and ablations write with Qwen3.8 27B so that differences come from the
  agent design. If GPT OSS 120B comes back, re-run the check and decide again; this only
  touches `configs/models.yaml`.

## Gate 0

Passed on 2026-12-15: the Lehmus table above shows which models support tool calling,
and samples/voices.wav plays two distinct voices.

## 2026-12-15 (walking skeleton)

- **Contracts are pydantic models that forbid unknown fields** (`extra="forbid"`), so a
  typo in a field name fails where the file is read instead of being silently dropped.
- **`factcheck.json` holds only the latest round**; the round history is in the manifest
  steps (`factcheck_1`, `revise_1`, `factcheck_2`, ...), which keeps the file format small.
- **Host and Expert share `dialogue_raw.jsonl`**: the Host writes its questions, then the
  Expert rewrites the file with its answers interleaved (odd turns host, even turns expert).
- **Canned answers live next to each LLM call** (`llm.json(..., fake=...)`), so each stub
  shows the exact shape the real call must return, and `--fake-llm` needs no separate
  fixture files.
- **Offline runs use beeps instead of Kokoro**, so `make check` takes about a second and
  needs neither the model download nor a GPU. Real runs use Kokoro.
- **Orchestration is a fixed sequence for now** (`pipeline.Producer`). The Microsoft Agent
  Framework manager agent replaces it in Phase 4 and calls the same `run()` functions.
- **Lehmus quirks found on the first real calls:** Qwen3.8 27B rejects a `system` role
  message through the Responses API (HTTP 400), so system text is sent in the
  `instructions` field; and the server does not store responses (`previous_response_id`
  gives HTTP 501), so every request sets `store: false`.

## 2026-12-15 (Researcher)

- **Notes are source passages, not model answers.** Each note is a paragraph from
  Wikipedia or an arXiv abstract, so the Expert and Fact-Checker work from real text.
- **Notes keep what the search found** (like STORM's information table): the passages the
  answer cited plus the top 3 by reranker score, if the score is at least 0.1. Keeping
  only cited passages gave 10 to 19 notes per topic, below Gate 2.
- **4 perspectives** (a basic-facts writer plus 3 discovered) x 3 turns per topic.
- **arXiv queries require every content word** (`all:a AND all:b`); a plain `all:` query
  returned unrelated physics papers for "history of coffee".
- **Wikipedia needs a User-Agent with contact info** (the repository URL), or it answers 403.
- **Gate 2 results:** Black holes 36 notes / 11 sources, History of coffee 34 / 13,
  Large language models 37 / 24; every outline segment cites 3 to 6 notes.

## 2026-12-16 (dialogue)

- **Host and Expert talk turn by turn** in one `dialogue` step (`agents/host.py` drives it and
  calls `agents/expert.answer`). Writing all questions first made the host unable to react.
  They remain separate agents with separate instructions and context.
- **The Expert searches all notes** (embeddings, then the reranker, with the segment's
  outline notes always in the pool), not only the segment's notes.
- **No meta talk on air:** expert answers that mention notes, passages or sources are
  re-asked once; the Writer is told the same.
- **Words per minute = 135**, measured on the Phase 2 episodes (speech plus pauses ran at
  118 to 149 wpm, 134 overall). An 8-minute episode is about 1,080 words.
- **Length control:** the Writer aims for target / segments words per segment and runs one
  lengthen or shorten pass if the total is more than 15% off.
- **Expert lines keep their sources:** if the Writer drops the ids of a factual expert line,
  the ids of the closest raw expert turn are put back; ids not used in the segment's raw
  turns are removed.
- **Gate 3 results:** Black holes 1,113 words, History of coffee 1,080, Large language models
  1,144 (target 1,080); no expert line without sources; coffee episode 7 min 43 s of audio.

## 2026-12-16 (Fact-Checker and Producer)

- **The Fact-Checker checks every line, host lines included**, in three steps per segment:
  claim splitting, note search per claim (embeddings + reranker, always including the
  line's cited notes), and batched verdicts with a strict rule ("supported" only if a note
  states it; a related note on a different point is "unsupported"). Lines with no
  checkable claim ("we don't know", questions, reactions) produce no claims, so they no
  longer inflate the support rate. Later rounds re-check only the revised lines.
- **The Producer is a Microsoft Agent Framework agent** (`OpenAIChatClient` on the Lehmus
  Responses API, `instruction_role="developer"`, `store=False`). Its tools are the
  specialist agents: run_research, add_research, write_dialogue, write_script,
  check_facts, revise_script, render_audio. It decides between extra research, revision
  and acceptance. The tools enforce order and limits (2 revisions, 1 extra research), and
  any step the agent leaves undone is finished in fixed order, so a run always completes.
  Offline runs call the same tools in fixed order.
- **Manifest gains `producer_summary`** (optional, default empty): an additive field, so the
  schema version stays 1.
- **Host lines that fail the check** are revised into questions or reactions, since the host
  states no facts.
- **Gate 4 results:** Black holes 73% -> 96% -> 100%, History of coffee 82% -> 98% -> 98%,
  Large language models 76% -> 82% -> 97%; 2 revisions each; 49 to 75 LLM calls per episode.
- **Fact-checker model stays Gemma4 31B:** on 9 hand-labelled lines (3 wrong) it caught all 3
  with the strict prompt; Qwen missed one and Muse flagged every correct line.
- **Revisions see the previous line** so an expert answer still answers the host's question;
  in one run a revision had removed the answer and only kept a supported but off-topic line.

## 2026-12-16: Revisions see every note

- Notes added by extra research never reached the Writer: `revise()` only looked at the line's own note ids and the Fact-Checker's `best_note_id`, both chosen before the new notes existed. Each revision now also searches all notes for the flagged claim (top 3).
- A host line flagged again in round 2 or later keeps only its questions. With no question it is cut, unless cutting it would put two expert lines next to each other; then it is rewritten like any other line. (Cutting whole lines first removed the question that opened a segment.)
- When the notes do not cover a point, the rewrite says it goes beyond the episode, instead of claiming that nobody knows.
- Rewrites that mention notes or sources on air are asked again once.
- The fact-check prompt allows two listed notes together to support a claim.
- Rerun of Large language models: support 70% -> 95% -> 100%; extra-research notes n032 and n033 are now cited in the final script.

## 2026-12-16: Orchestration pattern named and documented

- The course asks for a multi-agent orchestration pattern from Lecture 4. Symposium uses supervisor orchestration (the Producer), with sequential stages and concurrent per-segment workers inside it, and Reflection (Writer and Fact-Checker) as an agent design pattern. Group chat and Magentic are not claimed: the Host/Expert exchange is a fixed two-agent turn-taking, and the Producer chooses among a fixed set of guarded tools. Written up in docs/ARCHITECTURE.md with the diagram and the code locations; the README links to it.

## 2026-12-16: Phase 4 rerun and failure-path fixes

- Rerun of Large language models on 2da3102: support 70% -> 90% -> 97%, the segment-4 question is kept, host and expert alternate, extra-research notes cited three times.
- A run interrupted by sleep and a lost VPN showed two bugs. If the check after the last revision failed, the fallback did not check again and the run was marked ok; the fixed-order fallback now re-checks an unchecked revision, and a second failure fails the run. `symposium review` crashed on a failed check with no support rate; it now skips it and counts the run as failed.
- Keep the laptop on power during long runs: Windows Modern Standby drops the VPN.

## 2026-12-16: Voice output and show notes

- Loudness: each voice is measured over all its lines (ITU-R BS.1770, pyloudnorm) and brought to the target level, so host and expert are equally loud; then the whole episode is normalised to -16 LUFS (the usual podcast level) and a simple peak limiter keeps peaks under -1 dBFS. Per-line WAVs are cut from the finished episode so they match what is heard.
- `audio/timings.json` now records `duration_s`, `loudness_lufs` and `speaker_gain_db`.
- Show notes (`show_notes.md`) are built without an LLM from the outline, the script, the notes, the timings and the last fact check: title, hook, segments with start times, every cited source in order of first citation, and the support rate. A new `show_notes` step runs after the Producer finishes, also for runs without audio.
- `symposium make` prints the length, loudness, final support rate and the output paths.

## 2026-12-16: Gate 5 first run and fixes

- First real episode (Black holes, 0766c60): 7:16, support 75% -> 94% -> 100%, no failed step. The MP3 measured -17.1 LUFS integrated with a true peak of +0.1 dBTP: limiting had pulled the level under the target and MP3 encoding produced inter-sample overs.
- Fix: normalisation now repeats gain and limiting until the level is within 0.2 LU of -16 LUFS, and keeps the true peak (4x oversampled) under -2 dBTP, which leaves room for the MP3 encoder.
- Show notes list segment titles with start times only. The outline's takeaways were never fact-checked and could mention things the episode does not say.
- Two script problems seen in the coffee episode: an expert line said "in these notes" without being flagged, and a host reply kept a date the revised expert line no longer said. The Writer now rewords any line that talks about notes or sources, after writing and after each revision, and after changing an expert line it checks that the host's next reply still fits.

## 2026-12-16: More natural conversation (schema version 2)

- Listening to the first episode, the owner found the dialogue too scripted: strict turn-taking with even gaps. Real conversations overlap.
- `ScriptLine` gains `delivery`: `turn`, `interrupt` or `backchannel` (schema version 2; old runs read as `turn`). The Writer is asked for fillers, false starts, short laughs, finishing each other's thoughts, two or three backchannels and one or two interruptions per segment. `fix_delivery` turns a delivery back into `turn` where it does not fit (a backchannel longer than four words or from the same speaker, an interruption of one's own line, a segment's first line).
- Voice places lines on one timeline instead of joining them: an interruption starts 350 ms before the line it cuts into ends; a backchannel plays 7 dB quieter about 60% into the other speaker's line and does not move the timeline. TTS padding is trimmed from every clip, and pauses get a repeatable ±120 ms jitter so turn-taking does not sound metronomic.
- Per-line WAVs now hold each voice on its own, at its level in the episode, for lip sync later.
- The owner asked about cloning their own voice. Kokoro cannot clone. Candidates: Chatterbox Turbo (MIT, zero-shot cloning, tags such as [laugh]) and Kyutai Pocket TTS (100M, real time on CPU). Planned as an optional voice engine; Kokoro stays the default so evaluation is repeatable. Voice recordings stay out of the repository.
- Loudness follow-up (1bf296f reruns): true peaks were fixed (-2.6 and -2.1 dBTP) but the MP3s measured -17.8 and -17.1 LUFS, because each gain-then-limit pass lowered the level again. The limiter now measures peaks on a 4x oversampled copy (a true-peak limiter), and the gain before it is found by bisection so the limited result reaches -16 LUFS. On a synthetic speech-like test it lands at -16.0 LUFS with a true peak of -2.0 dBTP.
- First run with deliveries (a82bb53, Black holes): 1 interruption and 2 backchannels in the whole episode, all in the last segment, and most expert lines were 20-second monologues. Changes: the Writer prompt now requires at least two backchannels and one interruption per segment and lines under about 40 words; a segment that misses this is asked for once more; and any expert line over 45 words is split at a sentence boundary with a short host backchannel between the halves (both halves keep the note ids). This guarantees the listener hears the other person regularly even when the model ignores the request.
- Audio after a82bb53: -16.0 LUFS printed, -16.4 LUFS and -2.2 dBTP measured on the MP3. Target met.
- Speaking rate: trimming TTS padding raised the measured rate to about 162 wpm, so a 1,089-word script ran 6:43. `audio.words_per_minute` is now 160 (target about 1,280 words for 8 minutes).
- The Fact-Checker now also extracts facts that a host question takes for granted ("warping spacetime with a laser?"), which it used to skip as a question.
- Open: two lines of one episode can contradict each other (horizon vs photon sphere casting the shadow); the Fact-Checker judges lines one by one.

## 2026-12-16: One folder per agent

- Each agent moved from `symposium/agents/<name>.py` to `symposium/agents/<name>/` with `agent.py` (code), `prompts.py` (instructions to the model, where the agent has fixed ones) and `README.md` (role, model, inputs, outputs, tools, how to check it alone). Reviewers can read and test one agent without the rest; Lecture 4's "agent-friendly repos" point the same way. Imports are `from symposium.agents.<name> import agent as <name>`.
- New `symposium agent <name> <run folder>`: copies an earlier run (without audio) and runs only that agent on the copy, so one agent can be compared against the same inputs.

## 2026-12-16: Conversation rhythm, second pass

- d5a7fab run (Black holes): 7:49, -16.4 LUFS / -2.1 dBTP on the MP3, support 73% -> 97% -> 100%, 62 lines with 5 interruptions and 9 backchannels spread over all four segments (before: 27 lines, 1 and 2, all in the last segment).
- Remaining problems and fixes: no interrupted line actually stopped mid-sentence, so a segment now only counts as lively if an interruption follows a line ending in a dash; a dash at the start of a line is moved off; two full turns in a row by one speaker are joined (and split again with a backchannel if long); the prompt forbids the expert asking and answering its own question, repeating a point, deferring a point and then explaining it, and "Exactly" before a disagreement.
- f0dd42f run: 7:47, 74 lines, 12 backchannels, support 73% -> 95% -> 98%. Lines now ended on a dash, but the next speaker came in after a normal gap, so the listener heard a word break off and then silence. `fix_delivery` now makes the line after a dash an interruption when the speaker changes, and when the same speaker carries on it makes the backchannel in between the interruption.
- `symposium agent factchecker` ran as a later round on the copy (it kept factcheck.json). The copy now drops factcheck.json and factcheck_rounds/ for the Fact-Checker and the Writer, so they start from scratch.
- f01d6ba run: every line that ends in a dash is now followed by an interruption overlapping it by 0.35 s; 7:50, -16.4 LUFS.
- Important for evaluation: a from-scratch Fact-Checker run on the final script (`symposium agent factchecker`) gave 92% support where the loop's last round said 98.5%. The loop re-checks only revised lines and claim extraction varies between calls, so the last loop round is optimistic. Phase 6 reports grounding from an independent full check of the final script, not from the loop.
- The owner judged the Kokoro episode still unnatural: overlaps alone do not help when every line is read on its own with a flat tone. Next: try a dialogue TTS model that renders the whole exchange (Dia2, Apache 2.0, [S1]/[S2] tags, voice prompts per speaker, up to 2 minutes per generation) on the laptop's RTX 3050 (4 GB), against the same excerpt from Kokoro.
- The Writer's per-line style never reached the voice (it only chose the pause). `say()` now takes the style, and Kokoro uses a small speed change per style (excited 1.1, thoughtful 0.93, ...). Further overlap work is paused until an expressive engine has been compared by ear; the style argument is where such an engine will read the tone from.
- The owner heard D-10 and the interruptions still did not work. With Kokoro the cut-off line still ends in a falling, finished intonation and the interrupter does not react in tone, so an overlap sounds like two clips playing at once. Overlaps are now off by default (`audio.interrupt_overlap_ms: 0`): an interruption follows the cut-off line after 60 ms with no pause. Real interruptions are left to the dialogue engine test (Dia2).

## 2026-12-16: Dia2 as the voice engine, and spontaneous speech

- Listening test on the laptop (same 60 s excerpt, matched loudness): Kokoro "very bad", Dia2-1B with Kokoro voice prompts "better", Dia2 with its own voices unclear. Dia2-1B runs on the RTX 3050 (4 GB) with the weights kept in bfloat16 and loaded one tensor at a time; about 3.3x real time with voice prompts (1.2x measured with CUDA graphs and no prompts). The install folder is 9.4 GB.
- Dia2 becomes the voice engine when SYMPOSIUM_DIA2_DIR points to an install (`voices.engine: auto`); Kokoro stays as the fallback so a fresh clone without a GPU still runs. Dia2 runs in its own environment (Python 3.13, CUDA PyTorch) through `scripts/dia2_render.py`. The script is split into chunks of at most about 70 s, a new chunk at every segment, because Dia2 makes at most 120 s per call including the voice prompts. The prompts are one Kokoro sentence per speaker with Kokoro's own word times, so no Whisper download is needed. Line times come from Dia2's word start times.
- The owner still found the dialogue too orderly: no thinking pauses, no "good question", no hesitation. The Writer now asks for spontaneous speech (an occasional thinking opener before a harder question, '...' pauses, a few 'uh'/'um', self-corrections, the host thinking aloud, very uneven line lengths) without changing facts, and a segment without at least two such markers is asked for again. Dia2 voices these naturally; Kokoro could not.
- To check later: an automatic speech-recognition pass over the Dia2 audio (Lehmus serves whisper-large-v3) to catch skipped or garbled words.
- Follow-ups from the laptop: CUDA graphs work together with the voice prompts (about 1.45x real time instead of 3.3x), so `voices.dia2.cuda_graph` is on. A '...' inside a line is sent to Dia2 with a 0.3 s break tag, which it honours. Line times are now shifted by the silence trimmed from the start of each chunk, so they match the audio (needed for lip sync).

## 2026-12-16: Animated web player

- The owner wants the episode shown with two animated characters, like a reference picture of two cartoon podcasters facing each other at microphones, and online. The characters are our own drawings in that style (SVG): the host on the left, the expert on the right, microphones and a live sound wave between them. The picture itself is someone else's work and is not used.
- The animation runs in the browser instead of rendering a video: the mouth of whoever is speaking (from `timings.json`) opens with the loudness of the audio (Web Audio analyser), with head movement, blinking and a wave coloured by speaker. No GPU or video encoding is needed, and the same page works on GitHub Pages and inside a Django app.
- `symposium site` exports finished runs (MP3, show notes and one `episode.json` with lines, times, citations and sources) next to the player files.

## 2026-12-16: After the first full Dia2 episode

- Run D-11 (Black holes): 7:19, -16.4 LUFS, true peak -1.8 dB, support 0.714 -> 0.984 -> 1.0 over 63 claims, 9 Dia2 chunks, about 28 minutes on the laptop. Thinking pauses come out well ("Hmm... that's a good question." at 2:26).
- Dia2 swapped the voices in every chunk whose text opened with the expert ([S2]) and in none of the others; starting such a chunk with a host line fixed it in 2 of 2 tries. Likely cause: the expert voice prompt is the last thing Dia2 hears, so an opening [S2] reads as a change of speaker. Chunks now close before a host line when they get too long, and a chunk that still opens with the expert gets a host "Mm-hmm." lead-in that is cut out by its word time.
- The player loads the whole MP3 into memory, because simple servers without Range requests made seeking jump back to the start.
- `symposium site` takes the runs to publish (or `--all`) and leaves out test runs, so the owner chooses what goes online.
- The Writer moves toward the hand-written sample the owner liked: shorter expert lines (split above 32 words), no rhetorical questions from the expert, no repeated or summed-up points, and the host does not bring in technical terms first.

## 2026-12-17: Second full Dia2 episode, and a tidier Writer

- Run of 17 Dec (Black holes): 7:58, -16.4 LUFS, true peak -1.8 dB, support 0.707 -> 0.94 -> 0.985, 10 chunks, 18 minutes on the laptop. The voices stayed in place in every chunk (median pitch host 178-212 Hz, expert 101-133 Hz), and seeking works in the player on `python -m http.server`.
- The script was still more formal than the owner's sample (hesitations about 7x sparser), and showed new faults: one revised expert line grew to 76 words and the following lines then repeated it; the same stock openers came back three times each (segments are written in parallel and copied the prompt's examples); a late point was repeated over five lines; a revision said a point "is beyond what we can cover today"; the episode ended with no goodbye.
- Changes: a revision sees the next lines of its segment and may not take their points, and has a word limit; it no longer says that something is left out. One call over the whole script names lines that only repeat an earlier one, and they are cut (at most 15% of lines, never a host question that is answered next; nothing is reworded, so no fact changes). A stock opener used a second time is taken off the later line. The prompt no longer gives openers to copy and asks for a pause or 'uh' in about every second expert line; a segment is asked for again unless a third of its lines have one. The last segment ends with a short thanks and goodbye.
- A Dia2 chunk of fewer than 20 words joins the chunk before it in the same segment (one 4-second line had cost its own 19-second render).
- Third run (code b300a22) was a regression: 4:53 instead of 8 min, 832 words. Cutting repeats ran after writing and again after every revision (up to 15% each time) and removed answers, leaving unanswered host questions, host turns side by side and segments that open mid-answer; hesitations dropped to none. Voices were right in all chunks and the lead-in cut worked.
- Fix: repeats are cut only once, after writing, and only an expert line that continues an expert answer (the line before it, skipping backchannels, is the expert's in the same segment), together with the backchannel in front of it; at most 10% of lines. Host lines and the only answer to a question are never cut. A floor for hesitations: if fewer than 40% of expert lines have a pause or filler, a filler ('uh,', 'well,', ...) goes after the first comma of some more, or a '...' after the first words; no word changes. A Dia2 chunk under about 60 words (25 s) joins the chunk before it, across a segment border too, with a 0.8 s break.
- Fourth run (119721b): 6:14, support 0.62 -> 0.90 -> 0.96, voices right, no monologue, no stock openers, a goodbye, every chunk at least 22 s. Still short (22% under target) and the inserted '...' landed inside phrases ("A... black hole"). Fixes: the Writer aims 6% long and corrects length when it is more than 8% off (was 15%), since cuts and revisions shorten the script; a hesitation with no comma to follow is a short opener in front of the line ("So...", "Well,"), never a pause inside a phrase; a host line that asked a question keeps a question after a revision; a short host reaction that ends a segment is dropped when the host also opens the next one.
- Fifth run (d7634c4): 6:00, support 0.76 -> 0.93 -> 0.97, voices right, but the fillers added by code sounded glued on ("Hmm, The boundary", "Uh, well, Great question") and the episode was still short. The code that adds fillers is removed: pauses and fillers come only from the model again, with the earlier prompt (which gave more of them) plus "never the same opener twice in the episode". The Writer now aims 10% long, and a revised line may grow by up to 30%.
- Sixth run (0e10c3e): 6:24, support 0.74 -> 0.95 -> 0.98, voices right, fillers written by the model and natural again; segment 2 reads like the owner's sample. Still short, and once the expert was given the second half of the host's cut-off question. Fixes: an expert line that is only a question right after the host becomes the host's and joins the cut-off line; the words-per-minute rate is set to the measured Dia2 rate (1,070 words in 6:24, about 167), so the length target matches the audio.
- Seventh run (2c27b65): 5:53, support 0.75 -> 0.93 -> 0.98, voices right, segment 3 the most natural yet, no repeat loop on quantum gravity. Length is the main gap: the one length pass did not reach the target. The Writer now runs up to two length passes and asks each segment for its target plus half its shortfall, since the model lands short. A 77 s Dia2 chunk rendered very slowly, so merged chunks stay within 1.1x the chunk length.
