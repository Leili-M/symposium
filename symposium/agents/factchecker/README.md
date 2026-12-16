# Fact-Checker

Splits the script into short checkable claims (including facts a host question takes for granted) and judges each against the notes: supported, contradicted, unsupported or not factual. Lines with failed claims become revision requests. Segments are checked in parallel; later rounds re-check only revised lines.

| | |
|---|---|
| Model | Gemma4 31B, a different model family from the Writer, so the system does not grade its own work |
| Reads | `script.jsonl`, `notes.jsonl` |
| Writes | `factcheck.json`, `factcheck_rounds/round_<n>.json` |
| Calls | note search: embeddings and reranker. |

Files: `agent.py`: the agent's code, `prompts.py`: its instructions to the model.

How to check it on its own: `symposium agent factchecker runs/<folder>`. Tests: `tests/test_skeleton.py`, `tests/test_producer.py`.

The file formats are described in [docs/CONTRACTS.md](../../../docs/CONTRACTS.md).
