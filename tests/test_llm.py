"""llm.py: JSON repair, fake mode, cache and retries, with a mocked Lehmus server."""

import json

import httpx
import pytest
from pydantic import BaseModel

from symposium.config import Config
from symposium.llm import LLM, LLMError, parse_json


class Reply(BaseModel):
    topic: str
    segments: int


@pytest.mark.parametrize(
    "raw",
    [
        '{"topic": "x", "segments": 4}',
        'Sure!\n```json\n{"topic": "x", "segments": 4}\n```',
        '<think>hmm</think>{"topic": "x", "segments": 4,}',
        'Here it is: {"topic": "x", "segments": 4} hope it helps',
    ],
)
def test_parse_json_repairs_common_output(raw):
    assert parse_json(raw) == {"topic": "x", "segments": 4}


def test_fake_mode_returns_canned_answer():
    llm = LLM(Config.load(fake_llm=True))
    assert llm.json("host", "ignored", schema=Reply, fake={"topic": "x", "segments": 2}).segments == 2
    assert llm.usage.calls == 1
    with pytest.raises(LLMError):
        llm.text("host", "no canned answer")


def make_llm(tmp_path, monkeypatch, handler):
    monkeypatch.setenv("LEHMUS_API_KEY", "test-key")
    monkeypatch.setenv("LEHMUS_BASE_URL", "https://lehmus.test/v1")
    llm = LLM(
        Config.load(fake_llm=False),
        cache_dir=tmp_path / "cache",
        transport=httpx.MockTransport(handler),
        max_retries=3,
    )
    monkeypatch.setattr("symposium.llm.time.sleep", lambda s: None)
    return llm


def ok(text):
    return httpx.Response(
        200,
        json={
            "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}],
            "usage": {"input_tokens": 10, "output_tokens": 5},
        },
    )


def test_real_call_retries_repairs_and_caches(tmp_path, monkeypatch):
    calls = []

    def handler(request: httpx.Request):
        body = json.loads(request.content)
        calls.append(body)
        assert request.headers["authorization"] == "Bearer test-key"
        assert request.url.path == "/v1/responses"
        if len(calls) == 1:
            return httpx.Response(503, text="busy")
        if len(calls) == 2:
            return ok("not json at all")
        return ok('{"topic": "black holes", "segments": 4}')

    llm = make_llm(tmp_path, monkeypatch, handler)
    r = llm.json("producer", "plan it", schema=Reply)
    assert r == Reply(topic="black holes", segments=4)
    assert calls[0]["model"] == llm.model_for("producer")
    assert all(m["role"] == "user" for m in calls[0]["input"])
    assert "JSON" in calls[0]["instructions"] and calls[0]["store"] is False
    assert "not valid" in calls[2]["input"][-1]["content"]
    assert llm.usage.calls == 2 and llm.usage.tokens_in == 20

    # Same request again: served from the cache, no HTTP call.
    n = len(calls)
    assert llm.json("producer", "plan it", schema=Reply) == r
    assert len(calls) == n and llm.usage.cached == 2


def test_client_error_is_not_retried(tmp_path, monkeypatch):
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(404, text='model "x" not found or not ready')

    llm = make_llm(tmp_path, monkeypatch, handler)
    with pytest.raises(LLMError, match="404"):
        llm.text("producer", "hi")
    assert len(calls) == 1
