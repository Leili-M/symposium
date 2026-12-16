# Voice

Renders every line with the speaker's voice, levels the two voices, places the lines on one timeline (pauses, overlapping interruptions, quiet backchannels), brings the episode to -16 LUFS with a true-peak limiter and exports the MP3.

| | |
|---|---|
| Model | no language model; Kokoro-82M text to speech, run locally |
| Reads | `script.jsonl` |
| Writes | `audio/episode.mp3`, `audio/lines/<line_id>.wav`, `audio/timings.json` |
| Calls | Kokoro TTS (`symposium/tools/tts.py`), loudness and limiter (`symposium/tools/audio.py`), ffmpeg. |

Files: `agent.py`: the agent's code.

How to check it on its own: `symposium agent voice runs/<folder>`. Tests: `tests/test_audio.py`.

The file formats are described in [docs/CONTRACTS.md](../../../docs/CONTRACTS.md).
