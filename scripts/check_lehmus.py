"""Day-1 connectivity check for the Lehmus AI server.

For every chat model in configs/models.yaml it tests a plain call, a tool call and JSON
output, through both the Responses API and Chat Completions. It also tests the embedding,
reranker and Whisper endpoints, then prints a pass/fail table.

Needs the university VPN and a .env file with LEHMUS_API_KEY and LEHMUS_BASE_URL.

Usage:
    python scripts/check_lehmus.py            # run all checks
    python scripts/check_lehmus.py --list     # only list the model ids the server offers
    python scripts/check_lehmus.py --models gpt-oss-120b,Qwen3.8-27B
"""

from __future__ import annotations

import argparse
import io
import json
import math
import os
import struct
import sys
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import yaml

ROOT = Path(__file__).resolve().parent.parent
RESULTS_FILE = ROOT / ".cache" / "check_lehmus.json"

TOOL_SCHEMA = {
    "type": "object",
    "properties": {"city": {"type": "string", "description": "City name"}},
    "required": ["city"],
}
TOOL_PROMPT = "What is the weather in Oulu right now? Use the get_weather tool."
JSON_PROMPT = (
    'Return only a JSON object with keys "topic" (string) and "segments" (integer) '
    "for a podcast about black holes with 4 segments."
)


@dataclass
class Check:
    target: str
    name: str
    ok: bool | None = None  # None = skipped
    detail: str = ""
    seconds: float = 0.0


@dataclass
class Report:
    checks: list[Check] = field(default_factory=list)

    def add(self, c: Check) -> Check:
        self.checks.append(c)
        mark = {True: "PASS", False: "FAIL", None: "SKIP"}[c.ok]
        print(f"  {mark:4}  {c.target:<28} {c.name:<18} {c.detail}", flush=True)
        return c


def load_env() -> tuple[str, str]:
    try:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
    except ImportError:  # fall back to a minimal parser
        env_file = ROOT / ".env"
        if env_file.exists():
            for line in env_file.read_text().splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    key = os.environ.get("LEHMUS_API_KEY", "").strip()
    base = os.environ.get("LEHMUS_BASE_URL", "").strip().rstrip("/")
    if not key or not base:
        sys.exit("LEHMUS_API_KEY and LEHMUS_BASE_URL must be set in .env (see .env.example).")
    return key, base


def short(text: str, key: str, n: int = 110) -> str:
    text = " ".join(str(text).replace(key, "***").split())
    return text if len(text) <= n else text[: n - 3] + "..."


def response_text(data: dict) -> str:
    if data.get("output_text"):
        return data["output_text"]
    parts = []
    for item in data.get("output", []) or []:
        if item.get("type") == "message":
            for c in item.get("content", []) or []:
                if c.get("type") in ("output_text", "text"):
                    parts.append(c.get("text", ""))
    return "".join(parts)


def parse_json_text(text: str) -> dict | None:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{") :] if "{" in text else text
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None


def tone_wav(seconds: float = 1.0, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate)))
            for i in range(int(seconds * rate))
        )
        w.writeframes(frames)
    return buf.getvalue()


class Lehmus:
    def __init__(self, key: str, base: str, timeout: float):
        self.key = key
        self.base = base
        self.client = httpx.Client(
            headers={"Authorization": f"Bearer {key}"}, timeout=timeout
        )

    def post(self, path: str, **kw) -> httpx.Response:
        url = path if path.startswith("http") else f"{self.base}{path}"
        return self.client.post(url, **kw)

    def get(self, path: str) -> httpx.Response:
        return self.client.get(f"{self.base}{path}")


def run_check(report: Report, target: str, name: str, fn, key: str) -> Check:
    t0 = time.perf_counter()
    try:
        ok, detail = fn()
    except httpx.HTTPError as e:
        ok, detail = False, f"{type(e).__name__}: {e}"
    except Exception as e:  # noqa: BLE001 - a check must never crash the table
        ok, detail = False, f"{type(e).__name__}: {e}"
    return report.add(Check(target, name, ok, short(detail, key), time.perf_counter() - t0))


def http_error(r: httpx.Response) -> tuple[bool, str]:
    return False, f"HTTP {r.status_code}: {r.text[:200]}"


def chat_checks(api: Lehmus, report: Report, model: str) -> None:
    def responses_plain():
        r = api.post("/responses", json={"model": model, "input": "Reply with the word: pong"})
        if r.status_code != 200:
            return http_error(r)
        text = response_text(r.json())
        return bool(text.strip()), repr(text.strip()[:40])

    def chat_plain():
        r = api.post(
            "/chat/completions",
            json={"model": model, "messages": [{"role": "user", "content": "Reply: pong"}]},
        )
        if r.status_code != 200:
            return http_error(r)
        text = r.json()["choices"][0]["message"].get("content") or ""
        return bool(text.strip()), repr(text.strip()[:40])

    def responses_tool():
        tool = {
            "type": "function",
            "name": "get_weather",
            "description": "Get the current weather for a city",
            "parameters": TOOL_SCHEMA,
        }
        r = api.post(
            "/responses", json={"model": model, "input": TOOL_PROMPT, "tools": [tool]}
        )
        if r.status_code != 200:
            return http_error(r)
        calls = [o for o in r.json().get("output", []) if o.get("type") == "function_call"]
        if not calls:
            return False, "no function_call in output"
        return True, f"{calls[0].get('name')}({calls[0].get('arguments')})"

    def chat_tool():
        tool = {
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": "Get the current weather for a city",
                "parameters": TOOL_SCHEMA,
            },
        }
        r = api.post(
            "/chat/completions",
            json={
                "model": model,
                "messages": [{"role": "user", "content": TOOL_PROMPT}],
                "tools": [tool],
            },
        )
        if r.status_code != 200:
            return http_error(r)
        calls = r.json()["choices"][0]["message"].get("tool_calls") or []
        if not calls:
            return False, "no tool_calls in message"
        fn = calls[0]["function"]
        return True, f"{fn['name']}({fn['arguments']})"

    def json_output():
        r = api.post(
            "/chat/completions",
            json={
                "model": model,
                "messages": [{"role": "user", "content": JSON_PROMPT}],
                "response_format": {"type": "json_object"},
            },
        )
        mode = "json_object"
        if r.status_code != 200:  # some servers reject response_format; try plain prompt
            mode = "prompt only"
            r = api.post(
                "/chat/completions",
                json={"model": model, "messages": [{"role": "user", "content": JSON_PROMPT}]},
            )
        if r.status_code == 200:
            text = r.json()["choices"][0]["message"].get("content") or ""
        else:  # Chat Completions not available for this model; try the Responses API
            mode = "responses, prompt only"
            r = api.post("/responses", json={"model": model, "input": JSON_PROMPT})
            if r.status_code != 200:
                return http_error(r)
            text = response_text(r.json())
        obj = parse_json_text(text)
        if not isinstance(obj, dict) or "segments" not in obj:
            return False, f"not valid JSON ({mode}): {text[:60]!r}"
        return True, f"valid JSON ({mode})"

    for name, fn in [
        ("responses_plain", responses_plain),
        ("chat_plain", chat_plain),
        ("responses_tool", responses_tool),
        ("chat_tool", chat_tool),
        ("json_output", json_output),
    ]:
        run_check(report, model, name, fn, api.key)


def other_checks(api: Lehmus, report: Report, cfg: dict) -> None:
    emb, rer, whisper = cfg["embedding_model"], cfg["reranker_model"], cfg["whisper_model"]

    def embedding():
        r = api.post("/embeddings", json={"model": emb, "input": ["black holes", "podcast"]})
        if r.status_code != 200:
            return http_error(r)
        data = r.json()["data"]
        return len(data) == 2, f"{len(data)} vectors, dim {len(data[0]['embedding'])}"

    def reranker():
        body = {
            "model": rer,
            "query": "How do black holes form?",
            "documents": [
                "Stellar black holes form when a massive star collapses.",
                "Oulu is a city in northern Finland.",
            ],
        }
        root = api.base[: -len("/v1")] if api.base.endswith("/v1") else api.base
        tried = []
        for url in (f"{api.base}/rerank", f"{root}/rerank", f"{root}/v2/rerank"):
            r = api.post(url, json=body)
            tried.append(f"{url.removeprefix(root) or '/'}={r.status_code}")
            if r.status_code == 200:
                data = r.json()
                results = data.get("results") or data.get("data") or []
                if not results:
                    return False, f"200 but no results: {str(data)[:80]}"
                top = max(results, key=lambda x: x.get("relevance_score", x.get("score", 0)))
                return top.get("index") == 0, f"{url.removeprefix(root)}: top index {top.get('index')}"
        return False, "no rerank endpoint: " + ", ".join(tried)

    def transcription():
        sample = ROOT / "samples" / "voices.wav"
        audio = sample.read_bytes() if sample.exists() else tone_wav()
        src = "samples/voices.wav" if sample.exists() else "1 s test tone"
        r = api.post(
            "/audio/transcriptions",
            data={"model": whisper},
            files={"file": ("audio.wav", audio, "audio/wav")},
        )
        if r.status_code != 200:
            return http_error(r)
        text = r.json().get("text", "")
        return True, f"{src}: {text[:60]!r}"

    run_check(report, emb, "embedding", embedding, api.key)
    run_check(report, rer, "reranker", reranker, api.key)
    run_check(report, whisper, "whisper", transcription, api.key)


def list_models(api: Lehmus) -> list[str]:
    r = api.get("/models")
    r.raise_for_status()
    return sorted(m["id"] for m in r.json().get("data", []))


def print_summary(report: Report, chat_models: list[str]) -> None:
    cols = ["responses_plain", "chat_plain", "responses_tool", "chat_tool", "json_output"]
    by = {(c.target, c.name): c for c in report.checks}
    sym = {True: "pass", False: "FAIL", None: "skip"}
    print("\nChat models (paste into docs/DECISIONS.md):\n")
    print("| Model | " + " | ".join(cols) + " |")
    print("|---|" + "---|" * len(cols))
    for m in chat_models:
        row = [sym[by[(m, c)].ok] if (m, c) in by else "-" for c in cols]
        print(f"| {m} | " + " | ".join(row) + " |")
    others = [c for c in report.checks if c.name in ("embedding", "reranker", "whisper")]
    if others:
        print("\n| Endpoint | Model | Result |\n|---|---|---|")
        for c in others:
            print(f"| {c.name} | {c.target} | {sym[c.ok]} |")
    passed = sum(1 for c in report.checks if c.ok)
    print(f"\n{passed}/{len(report.checks)} checks passed.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="only list the server's model ids")
    ap.add_argument("--models", help="comma-separated chat model ids (default: configs/models.yaml)")
    ap.add_argument("--config", default=str(ROOT / "configs" / "models.yaml"))
    ap.add_argument("--timeout", type=float, default=90.0)
    ap.add_argument("--skip-endpoints", action="store_true", help="skip embedding/reranker/whisper")
    args = ap.parse_args()

    key, base = load_env()
    cfg = yaml.safe_load(Path(args.config).read_text())
    api = Lehmus(key, base, args.timeout)
    print(f"Lehmus base URL: {base}")

    try:
        available = list_models(api)
        print(f"Server offers {len(available)} models:")
        for m in available:
            print(f"  - {m}")
    except Exception as e:  # noqa: BLE001
        available = []
        print(f"Could not list models ({short(str(e), key)}). Is the VPN on?")
        if args.list:
            return 1
    if args.list:
        return 0

    chat_models = (
        [m.strip() for m in args.models.split(",") if m.strip()]
        if args.models
        else list(dict.fromkeys(cfg["chat_models"].values()))
    )
    if available:
        missing = [
            m
            for m in chat_models + [cfg["embedding_model"], cfg["reranker_model"], cfg["whisper_model"]]
            if m not in available
        ]
        if missing:
            print("\nNot in the server's list (fix ids in configs/models.yaml): " + ", ".join(missing))

    report = Report()
    for m in chat_models:
        print(f"\n[{m}]")
        chat_checks(api, report, m)
    if not args.skip_endpoints:
        print("\n[endpoints]")
        other_checks(api, report, cfg)

    print_summary(report, chat_models)
    RESULTS_FILE.parent.mkdir(exist_ok=True)
    RESULTS_FILE.write_text(
        json.dumps(
            {
                "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "base_url": base,
                "available_models": available,
                "checks": [c.__dict__ for c in report.checks],
            },
            indent=2,
        )
    )
    print(f"Saved details to {RESULTS_FILE.relative_to(ROOT)}")
    return 0 if all(c.ok is not False for c in report.checks) else 1


if __name__ == "__main__":
    sys.exit(main())
