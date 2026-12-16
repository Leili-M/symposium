# Writer

Turns the raw dialogue into the spoken script: natural wording, short lines, reactions, interruptions and listener backchannels, a style per line, and the note ids of every factual line. Writes the four segments in parallel and keeps the episode near its target length. In revision mode it rewrites only the lines the Fact-Checker flagged, with a fresh search over all notes.

| | |
|---|---|
| Model | Qwen3.8 27B |
| Reads | `brief.json`, `dialogue_raw.jsonl`; for revisions `factcheck.json` and `notes.jsonl` |
| Writes | `script.jsonl` |
| Calls | note search for revisions. |

Files: `agent.py`: the agent's code, `prompts.py`: its instructions to the model.

How to check it on its own: `symposium script "Black holes"` or `symposium agent writer runs/<folder>`. Tests: `tests/test_dialogue.py`.

The file formats are described in [docs/CONTRACTS.md](../../../docs/CONTRACTS.md).
