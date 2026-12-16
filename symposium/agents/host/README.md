# Host

The curious host. Builds the raw dialogue turn by turn: opens the show, asks the listener's questions, follows up on the expert's answers and links the segments. The host states no facts; every answer comes from the Expert.

| | |
|---|---|
| Model | Qwen3.8 27B |
| Reads | `brief.json`, `outline.json`, `notes.jsonl` |
| Writes | `dialogue_raw.jsonl` |
| Calls | the Expert (called for every answer). |

Files: `agent.py`: the agent's code, `prompts.py`: its instructions to the model.

How to check it on its own: `symposium agent host runs/<folder>` (runs the Host and the Expert together). Tests: `tests/test_dialogue.py`.

The file formats are described in [docs/CONTRACTS.md](../../../docs/CONTRACTS.md).
