# Expert

The guest. Answers each host question only from the notes that the note search finds for it, cites the note ids it used, and says naturally when something goes beyond the episode. A reply that talks about "the notes" on air is asked for again.

| | |
|---|---|
| Model | Qwen3.8 27B |
| Reads | the question, the last turns, the notes found for it |
| Writes | answers inside `dialogue_raw.jsonl` |
| Calls | note search: embeddings and reranker (`symposium/tools/notes.py`). |

Files: `agent.py`: the agent's code, `prompts.py`: its instructions to the model.

How to check it on its own: Runs inside the Host's dialogue step: `symposium agent host runs/<folder>`.

The file formats are described in [docs/CONTRACTS.md](../../../docs/CONTRACTS.md).
