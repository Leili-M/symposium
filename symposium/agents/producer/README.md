# Producer

The supervisor. Writes the episode brief, then, as a Microsoft Agent Framework agent, decides which specialist to call next through seven tools, and accepts the script when it passes the fact check or the revision limit is reached.

| | |
|---|---|
| Model | Qwen3.8 27B (`agents.producer` in configs/models.yaml) |
| Reads | the topic; tool results (support rate, flagged claims) |
| Writes | `brief.json`, `manifest.json` (`producer_summary`) |
| Calls | `run_research`, `add_research`, `write_dialogue`, `write_script`, `check_facts`, `revise_script`, `render_audio`. The tools enforce the order and the limits (two revisions, one extra research round). |

Files: `agent.py`: the agent's code, `prompts.py`: its instructions to the model.

How to check it on its own: Runs the whole episode: `symposium review "Black holes"` (no audio) or `symposium make "Black holes"`. Tests: `tests/test_producer.py` (a scripted Responses API drives the agent).

The file formats are described in [docs/CONTRACTS.md](../../../docs/CONTRACTS.md).
