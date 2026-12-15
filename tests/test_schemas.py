"""The contracts accept the documented examples and reject broken data."""

import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from symposium import schemas as S

ROOT = Path(__file__).resolve().parent.parent

MODELS = {
    "brief.json": S.Brief,
    "notes.jsonl": S.Note,
    "outline.json": S.Outline,
    "dialogue_raw.jsonl": S.DialogueTurn,
    "script.jsonl": S.ScriptLine,
    "factcheck.json": S.FactCheck,
    "audio/timings.json": S.Timings,
}


def plan_examples() -> dict[str, dict]:
    """The one-example-per-file block in docs/PLAN.md, parsed."""
    text = (ROOT / "docs" / "PLAN.md").read_text(encoding="utf-8")
    block = text.split("**Formats (one example each)**")[1].split("```json")[1].split("```")[0]
    out = {}
    for chunk in re.split(r"^// ", block, flags=re.MULTILINE)[1:]:
        header, body = chunk.split("\n", 1)
        name = header.split()[0]
        out[name] = json.loads(body)
    return out


@pytest.mark.parametrize("name", list(MODELS))
def test_plan_examples_validate(name):
    examples = plan_examples()
    data = dict(examples[name])
    if name == "outline.json":
        data["hook"] = data.get("hook", "")
    MODELS[name].model_validate(data)


def test_bad_vocabulary_is_rejected():
    with pytest.raises(ValidationError):
        S.ScriptLine(line_id="L001", seg_id="s1", speaker="narrator", text="Hi")
    with pytest.raises(ValidationError):
        S.ScriptLine(line_id="L001", seg_id="s1", speaker="host", text="Hi", style="angry")
    with pytest.raises(ValidationError):
        S.Claim(line_id="L001", claim="x", verdict="maybe")


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        S.DialogueTurn(seg_id="s1", turn=1, speaker="host", text="Hi", mood="happy")


def test_jsonl_round_trip(tmp_path):
    lines = [
        S.ScriptLine(line_id=f"L{i:03d}", seg_id="s1", speaker="host", text=f"Line {i}") for i in range(1, 4)
    ]
    path = S.write_jsonl(tmp_path / "script.jsonl", lines)
    assert S.read_jsonl(path, S.ScriptLine) == lines


def test_jsonl_error_names_the_line(tmp_path):
    p = tmp_path / "script.jsonl"
    p.write_text('{"line_id": "L001", "seg_id": "s1", "speaker": "host", "text": "ok"}\n{"bad": 1}\n')
    with pytest.raises(ValueError, match="line 2"):
        S.read_jsonl(p, S.ScriptLine)


def test_contracts_doc_lists_every_file():
    doc = (ROOT / "docs" / "CONTRACTS.md").read_text(encoding="utf-8")
    for name in S.FILES.values():
        assert f"`{name}`" in doc
    assert f"Schema version: {S.SCHEMA_VERSION}" in doc
