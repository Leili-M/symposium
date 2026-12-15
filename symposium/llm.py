"""The only way agents talk to language models.

Adds the Lehmus base URL and key from .env, a disk cache, retries, JSON parsing and
validation, usage counting, and a fake mode that returns canned answers for offline runs.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from symposium.cache import DiskCache, request_key
from symposium.config import ROOT, Config

M = TypeVar("M", bound=BaseModel)
Fake = Any | Callable[[], Any]

RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


class LLMError(RuntimeError):
    pass


@dataclass
class Usage:
    calls: int = 0
    cached: int = 0
    tokens_in: int = 0
    tokens_out: int = 0

    def copy(self) -> Usage:
        return Usage(self.calls, self.cached, self.tokens_in, self.tokens_out)

    def __sub__(self, other: Usage) -> Usage:
        return Usage(
            self.calls - other.calls,
            self.cached - other.cached,
            self.tokens_in - other.tokens_in,
            self.tokens_out - other.tokens_out,
        )


def load_env() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ROOT / ".env")


def response_text(data: dict) -> str:
    """Text of a Responses API result (output_text, or the message items joined)."""
    if data.get("output_text"):
        return data["output_text"]
    parts = []
    for item in data.get("output") or []:
        if item.get("type") == "message":
            for c in item.get("content") or []:
                if c.get("type") in ("output_text", "text"):
                    parts.append(c.get("text", ""))
    return "".join(parts)


def parse_json(text: str) -> Any:
    """Parse JSON from model output: strips code fences, thinking blocks, extra prose and
    trailing commas."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if not starts:
        raise ValueError("no JSON object in model output")
    start = min(starts)
    end = max(text.rfind("}"), text.rfind("]"))
    candidate = text[start : end + 1]
    candidate = re.sub(r",\s*([}\]])", r"\1", candidate)
    return json.loads(candidate)


_WORD = re.compile(r"[a-z0-9]+")
_STOP = set(
    "the a an of and or to in on for is are was were be by with as at from that this it its "
    "what how why who".split()
)


def overlap_score(query: str, doc: str) -> float:
    """Share of the query's content words that appear in the document."""
    q = {w for w in _WORD.findall(query.lower()) if w not in _STOP}
    if not q:
        return 0.0
    d = set(_WORD.findall(doc.lower()))
    return len(q & d) / len(q)


def hashed_vector(text: str, dim: int = 256) -> list[float]:
    """Offline stand-in for an embedding: normalised bag of hashed words."""
    import hashlib

    vec = [0.0] * dim
    for w in _WORD.findall(text.lower()):
        if w in _STOP:
            continue
        h = int(hashlib.md5(w.encode()).hexdigest(), 16)
        vec[h % dim] += 1.0
    norm = sum(x * x for x in vec) ** 0.5 or 1.0
    return [x / norm for x in vec]


class LLM:
    def __init__(
        self,
        cfg: Config,
        fake: bool | None = None,
        cache_dir: Path | None = None,
        use_cache: bool = True,
        transport: httpx.BaseTransport | None = None,
        max_retries: int = 3,
        timeout: float = 120.0,
    ):
        self.cfg = cfg
        self.fake = cfg.fake_llm if fake is None else fake
        self.cache = DiskCache(cache_dir or ROOT / ".cache" / "llm", enabled=use_cache)
        self.max_retries = max_retries
        self.usage = Usage()
        self._lock = threading.Lock()
        self._client: httpx.Client | None = None
        self._transport = transport
        self._timeout = timeout

    # -- connection ------------------------------------------------------------------

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            load_env()
            key = os.environ.get("LEHMUS_API_KEY", "").strip()
            base = os.environ.get("LEHMUS_BASE_URL", "").strip().rstrip("/")
            if not key or not base:
                raise LLMError(
                    "LEHMUS_API_KEY and LEHMUS_BASE_URL must be set in .env (or run with --fake-llm)."
                )
            self._client = httpx.Client(
                base_url=base,
                headers={"Authorization": f"Bearer {key}"},
                timeout=self._timeout,
                transport=self._transport,
            )
        return self._client

    def model_for(self, agent: str) -> str:
        return self.cfg.models.model_for(agent)

    # -- public API ------------------------------------------------------------------

    def text(
        self,
        agent: str,
        prompt: str,
        *,
        system: str | None = None,
        temperature: float = 0.0,
        fake: Fake = None,
    ) -> str:
        """One completion as plain text."""
        if self.fake:
            return str(self._fake(agent, fake))
        return self._complete(agent, prompt, system, temperature)

    def json(
        self,
        agent: str,
        prompt: str,
        *,
        schema: type[M] | None = None,
        system: str | None = None,
        temperature: float = 0.0,
        fake: Fake = None,
        repair_rounds: int = 2,
    ) -> Any:
        """One completion parsed as JSON, validated against `schema` when given.

        On invalid JSON or a schema error the model is asked again with the error,
        up to `repair_rounds` times.
        """
        if self.fake:
            value = self._fake(agent, fake)
            return schema.model_validate(value) if schema else value

        sys_prompt = (system + "\n\n" if system else "") + "Answer with valid JSON only."
        current = prompt
        last_error = ""
        for _attempt in range(repair_rounds + 1):
            raw = self._complete(agent, current, sys_prompt, temperature, json_mode=True)
            try:
                value = parse_json(raw)
                return schema.model_validate(value) if schema else value
            except (ValueError, ValidationError) as e:
                last_error = str(e)[:800]
                current = (
                    f"{prompt}\n\nYour previous answer was not valid:\n{last_error}\n"
                    "Return corrected JSON only."
                )
        raise LLMError(f"{agent}: no valid JSON after {repair_rounds + 1} tries: {last_error}")

    def embed(self, texts: list[str], batch: int = 32) -> list[list[float]]:
        """Embedding vectors from the Lehmus embedding model (hashed word vectors in fake
        mode). Each text is cached on its own, so re-indexing the same notes is free."""
        if self.fake:
            return [hashed_vector(t) for t in texts]
        model = self.cfg.models.embedding_model
        out: list[list[float] | None] = [None] * len(texts)
        missing = []
        for i, text in enumerate(texts):
            hit = self.cache.get(request_key({"api": "embeddings", "model": model, "input": text}))
            if hit is not None:
                out[i] = hit
            else:
                missing.append(i)
        for start in range(0, len(missing), batch):
            idx = missing[start : start + batch]
            data = self._post("/embeddings", {"model": model, "input": [texts[i] for i in idx]})
            items = sorted(data["data"], key=lambda d: d.get("index", 0))
            for i, item in zip(idx, items, strict=True):
                out[i] = item["embedding"]
                self.cache.set(request_key({"api": "embeddings", "model": model, "input": texts[i]}), out[i])
        return [v for v in out if v is not None]

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        """Relevance score per document (higher is better).

        Uses the Lehmus reranker; in fake mode, or if the reranker fails, falls back to
        word overlap so research never stops on it.
        """
        if not documents:
            return []
        if self.fake:
            return [overlap_score(query, d) for d in documents]
        payload = {"model": self.cfg.models.reranker_model, "query": query, "documents": documents}
        key = request_key({"api": "rerank", **payload})
        hit = self.cache.get(key)
        if hit is not None:
            return hit
        try:
            data = self._post(self.cfg.models.reranker_path, payload)
            results = data.get("results") or data.get("data") or []
            scores = [0.0] * len(documents)
            for r in results:
                scores[int(r["index"])] = float(r.get("relevance_score", r.get("score", 0.0)))
        except (LLMError, KeyError, ValueError, TypeError):
            return [overlap_score(query, d) for d in documents]
        self.cache.set(key, scores)
        return scores

    # -- internals -------------------------------------------------------------------

    def _fake(self, agent: str, fake: Fake) -> Any:
        if fake is None:
            raise LLMError(f"{agent}: no canned answer for --fake-llm mode")
        with self._lock:
            self.usage.calls += 1
        return fake() if callable(fake) else fake

    def _complete(
        self,
        agent: str,
        prompt: str,
        system: str | None,
        temperature: float,
        json_mode: bool = False,
    ) -> str:
        model = self.model_for(agent)
        # Lehmus rejects a "system" role message for some models (HTTP 400), so system
        # text goes in the Responses API "instructions" field. store=False because the
        # server does not keep responses (previous_response_id returns 501).
        payload = {
            "model": model,
            "input": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "store": False,
        }
        if system:
            payload["instructions"] = system

        key = request_key({"api": "responses", **payload})
        hit = self.cache.get(key)
        if hit is not None:
            with self._lock:
                self.usage.cached += 1
            return hit["text"]

        data = self._post("/responses", payload)
        text = response_text(data)
        if not text.strip():
            raise LLMError(f"{agent}: empty answer from {model}")
        usage = data.get("usage") or {}
        with self._lock:
            self.usage.calls += 1
            self.usage.tokens_in += int(usage.get("input_tokens") or 0)
            self.usage.tokens_out += int(usage.get("output_tokens") or 0)
        self.cache.set(key, {"text": text, "usage": usage, "model": model})
        return text

    def _post(self, path: str, payload: dict) -> dict:
        delay = 2.0
        for attempt in range(1, self.max_retries + 1):
            try:
                r = self.client.post(path, json=payload)
            except httpx.TransportError as e:
                if attempt == self.max_retries:
                    raise LLMError(f"cannot reach Lehmus ({e}); is the VPN on?") from e
            else:
                if r.status_code == 200:
                    return r.json()
                if r.status_code not in RETRY_STATUS or attempt == self.max_retries:
                    raise LLMError(f"HTTP {r.status_code} from {path}: {r.text[:300]}")
            time.sleep(delay)
            delay *= 2
        raise LLMError("unreachable")
