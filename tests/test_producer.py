"""The Producer agent (Microsoft Agent Framework) against a scripted Responses API."""

import json

import httpx
import pytest

from symposium.agents.producer import agent as producer
from symposium.config import Config
from symposium.llm import LLM
from symposium.pipeline import StepRunner, new_manifest, new_run_dir
from symposium.schemas import FactCheck, read_json

PLAN = [
    "run_research",
    "write_dialogue",
    "write_script",
    "check_facts",
    "revise_script",
    "check_facts",
    "render_audio",
]


def response(output, n):
    return {
        "id": f"resp_{n}",
        "object": "response",
        "created_at": 0,
        "model": "test",
        "status": "completed",
        "output": output,
        "parallel_tool_calls": False,
        "tool_choice": "auto",
        "tools": [],
        "usage": {
            "input_tokens": 1,
            "output_tokens": 1,
            "total_tokens": 2,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens_details": {"reasoning_tokens": 0},
        },
    }


@pytest.fixture
def scripted_client():
    from openai import AsyncOpenAI

    seen = []

    def handler(request: httpx.Request):
        body = json.loads(request.content)
        seen.append(body)
        assert body.get("store") is False
        done = sum(
            1
            for item in body["input"]
            if isinstance(item, dict) and item.get("type") == "function_call_output"
        )
        n = len(seen)
        if done < len(PLAN):
            out = [
                {
                    "type": "function_call",
                    "id": f"fc_{n}",
                    "call_id": f"call_{n}",
                    "name": PLAN[done],
                    "arguments": "{}",
                    "status": "completed",
                }
            ]
        else:
            out = [
                {
                    "type": "message",
                    "id": f"msg_{n}",
                    "role": "assistant",
                    "status": "completed",
                    "content": [
                        {"type": "output_text", "text": "Revised once, then accepted.", "annotations": []}
                    ],
                }
            ]
        return httpx.Response(200, json=response(out, n))

    client = AsyncOpenAI(
        api_key="test",
        base_url="https://lehmus.test/v1",
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    return client, seen


def test_producer_agent_drives_the_episode(tmp_path, scripted_client):
    client, seen = scripted_client
    cfg = Config.load(fake_llm=False)
    llm = LLM(cfg, fake=True)  # specialists use canned answers; the Producer uses the mock API
    run_dir = new_run_dir("Black holes", "D", tmp_path)
    runner = StepRunner(run_dir, cfg, llm, new_manifest(run_dir, "Black holes", "D", cfg), log=lambda m: None)
    runner.step("brief", producer.run, topic="Black holes", episode_id=run_dir.name)

    summary = producer.produce(runner, "Black holes", async_client=client)

    names = [s.name for s in runner.manifest.steps]
    assert names == [
        "brief",
        "research",
        "dialogue",
        "write",
        "factcheck_1",
        "revise_1",
        "factcheck_2",
        "voice",
    ]
    assert "Revised once" in summary and "Remaining steps" not in summary
    assert read_json(run_dir / "factcheck.json", FactCheck).passed
    assert "Producer" in json.dumps(seen[0])  # the instructions reached the model


def test_tools_refuse_out_of_order_and_limit_revisions(tmp_path):
    cfg = Config.load(fake_llm=True)
    llm = LLM(cfg)
    run_dir = new_run_dir("t", "D", tmp_path)
    runner = StepRunner(run_dir, cfg, llm, new_manifest(run_dir, "t", "D", cfg), log=lambda m: None)
    runner.step("brief", producer.run, topic="t", episode_id=run_dir.name)
    tools = producer.EpisodeTools(runner, voice=False)
    assert tools.write_script().startswith("Not yet")
    assert tools.check_facts().startswith("Not yet")
    tools.run_research()
    tools.write_dialogue()
    tools.write_script()
    assert tools.check_facts().startswith("FAILED")
    assert "has not changed" in tools.check_facts()
    assert tools.revise_script().startswith("Revision ok")
    assert tools.check_facts().startswith("PASSED")
    assert tools.revise_script().startswith("Nothing to revise")
    assert "switched off" in tools.render_audio()


def test_failed_step_is_reported_and_can_be_retried(tmp_path, monkeypatch):
    cfg = Config.load(fake_llm=True)
    llm = LLM(cfg)
    run_dir = new_run_dir("t", "D", tmp_path)
    runner = StepRunner(run_dir, cfg, llm, new_manifest(run_dir, "t", "D", cfg), log=lambda m: None)
    runner.step("brief", producer.run, topic="t", episode_id=run_dir.name)
    tools = producer.EpisodeTools(runner, voice=False)
    run_research, write_dialogue, write_script = tools.all()[0], tools.all()[2], tools.all()[3]
    run_research()
    write_dialogue()

    from symposium.agents.writer import agent as writer

    real = writer.run
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("server hiccup")
        return real(*a, **k)

    monkeypatch.setattr(writer, "run", flaky)
    first = write_script()
    assert "failed" in first and "call it again" in first
    assert write_script().startswith("Script ok")
    assert runner.manifest.status == "running"


def test_unchecked_last_revision_is_checked_before_finishing(tmp_path, monkeypatch):
    cfg = Config.load(fake_llm=True)
    cfg.factcheck.max_rounds = 1
    llm = LLM(cfg)
    run_dir = new_run_dir("t", "D", tmp_path)
    runner = StepRunner(run_dir, cfg, llm, new_manifest(run_dir, "t", "D", cfg), log=lambda m: None)
    runner.step("brief", producer.run, topic="t", episode_id=run_dir.name)
    tools = producer.EpisodeTools(runner, voice=False)
    tools.run_research()
    tools.write_dialogue()
    tools.write_script()
    tools.check_facts()
    tools.revise_script()

    from symposium.agents.factchecker import agent as factchecker

    real = factchecker.run

    def offline(*a, **k):
        raise RuntimeError("cannot reach the server")

    monkeypatch.setattr(factchecker, "run", offline)
    check = tools.all()[4]
    assert "failed" in check()
    monkeypatch.setattr(factchecker, "run", real)
    tools.finish_fixed()
    names = [(s.name, s.status) for s in runner.manifest.steps if s.name.startswith("factcheck_")]
    assert names[-1][1] != "failed"
    assert read_json(run_dir / "factcheck.json", FactCheck).round == 2
