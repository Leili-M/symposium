# Researcher

STORM-style research: finds four perspectives on the topic, runs a short question-and-answer conversation for each over Wikipedia and arXiv, keeps the best-ranked source passages as notes, and builds the outline (segments with goals and note ids). On request from the Producer it researches one gap more (`run_extra`).

| | |
|---|---|
| Model | Qwen3.8 27B (`researcher`, `outline`) |
| Reads | `brief.json` |
| Writes | `notes.jsonl`, `outline.json` |
| Calls | Wikipedia search and pages, arXiv search (`symposium/tools/search.py`), embeddings and reranker (`symposium/tools/notes.py`). |

Files: `agent.py`: the agent's code.

How to check it on its own: `symposium research "Black holes"` or `symposium agent researcher runs/<folder>`. Tests: `tests/test_researcher.py`.

The file formats are described in [docs/CONTRACTS.md](../../../docs/CONTRACTS.md).
