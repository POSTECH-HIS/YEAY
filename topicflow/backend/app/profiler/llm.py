"""Local LLM client for interest inference (Ollama on this server only).

Ported from feat/interest-profiler (`inference/client.py`). The hosted providers (OpenAI, Anthropic) of the original
were removed on purpose: YouTube titles are personal data and every model call of this project stays on the lab
server (CLAUDE.md, docs/ARCHITECTURE.md §8). The pipeline depends on the `InterestLLM` protocol, so tests use a fake.

Talks to Ollama's /api/chat with httpx (synchronous: the pipeline runs in a worker thread, see usermodel/service.py)
instead of the `ollama` package, so the backend needs no extra dependency.
"""
from __future__ import annotations

import threading
from collections import Counter
from typing import Protocol

import httpx
from pydantic import BaseModel

from .schema import LLMInterestList

DEFAULT_OLLAMA_MODEL = "qwen3:8b"  # what the prompts were tuned on (profiler NOTES, 2026-11-17)


class InferenceError(RuntimeError):
    pass


class PromptTooLong(InferenceError):
    """The input doesn't fit the local model's context; the pipeline splits and retries."""


class Cancelled(InferenceError):
    """The build was cancelled (slot deleted / data erased) between two calls."""


class LLMUnavailable(InferenceError):
    """Ollama is not reachable or answered with an HTTP error."""


class InterestLLM(Protocol):
    model_id: str

    def infer(self, system: str, user: str, schema: type[BaseModel] = LLMInterestList) -> BaseModel: ...


# Array caps enforced by Ollama's grammar-constrained decoding. Small models
# under constrained decoding tend to degenerate into enumerating IDs
# ("c25", "c26", ... "c60"); a maxItems cap makes that impossible.
ARRAY_CAPS = {
    "LLMCandidateList": {"evidence_ids": 6, "interests": 10},
    "LLMInterestList": {"evidence_ids": 8, "interests": 25},
    "LLMAliases": {"names": 5},
}


def _cap_arrays(schema: dict, caps: dict[str, int]) -> dict:
    def walk(node):
        if isinstance(node, dict):
            for key, val in node.items():
                if key == "properties" and isinstance(val, dict):
                    for prop, spec in val.items():
                        if prop in caps and isinstance(spec, dict) and spec.get("type") == "array":
                            spec["maxItems"] = caps[prop]
                walk(val)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(schema)
    return schema


class OllamaInterestLLM:
    """Local model via Ollama, with JSON-schema constrained output.

    Local models have small default context windows (Ollama silently truncates
    the prompt), so num_ctx is set explicitly and truncation is detected from
    prompt_eval_count. Use together with chunked inference in the pipeline.
    """

    # (num_ctx, num_predict) per output schema: candidate lists are short; the final
    # list (merge step or a single small input like music) needs more room.
    BUDGETS = {
        "LLMCandidateList": (8192, 1024),
        "LLMDescription": (4096, 768),
        "LLMCategory": (4096, 256),
        "LLMPersonKind": (4096, 256),
        "LLMCulture": (4096, 256),
        "LLMAliases": (4096, 256),
        "LLMSameEntity": (4096, 256),
        "LLMTopicSupport": (4096, 256),
        "LLMInterestList": (12288, 4096),
    }

    def __init__(self, base_url: str, model: str = DEFAULT_OLLAMA_MODEL, think: bool = False, timeout: float = 900.0,
                 transport: httpx.BaseTransport | None = None, cancel: threading.Event | None = None,
                 concurrency: int = 1):
        self.base_url = base_url.rstrip("/")
        # independent calls the pipeline may have in flight at once (pipeline.CountingLLM.map); only useful when the
        # Ollama instance decodes several requests together (OLLAMA_NUM_PARALLEL >= concurrency), else they queue
        self.concurrency = max(1, concurrency)
        self.model_id = model
        self.think = think
        self.timeout = timeout
        self.transport = transport
        self.cancel = cancel or threading.Event()
        self.last_usage = None
        self.calls = 0
        # per output schema: prompt/output tokens and Ollama's own timings (seconds), counts only: where a build's
        # time goes (prompt evaluation vs generation vs model (re)loads) without logging any content
        self.usage: dict[str, Counter] = {}
        self._usage_lock = threading.Lock()

    @property
    def cache_id(self) -> str:
        """Cache key component: thinking on/off produces different outputs."""
        return self.model_id + ("+think" if self.think else "")

    def infer(self, system: str, user: str, schema: type[BaseModel] = LLMInterestList) -> BaseModel:
        if self.cancel.is_set():
            raise Cancelled("cancelled")
        # num_predict is a hard cap: small models can loop under constrained decoding.
        num_ctx, num_predict = self.BUDGETS.get(schema.__name__, (12288, 4096))
        body = {
            "model": self.model_id,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "format": _cap_arrays(schema.model_json_schema(), ARRAY_CAPS.get(schema.__name__, {})),
            "options": {"num_ctx": num_ctx, "num_predict": num_predict, "temperature": 0},
            "think": self.think,
            "stream": False,
        }
        try:
            with httpx.Client(timeout=self.timeout, transport=self.transport) as http:
                r = http.post(f"{self.base_url}/api/chat", json=body)
        except httpx.HTTPError as exc:
            raise LLMUnavailable(type(exc).__name__) from None
        if self.cancel.is_set():  # cancelled while the call ran: nothing of it may be written (slot being deleted)
            raise Cancelled("cancelled")
        if r.status_code != 200:
            raise LLMUnavailable(f"http_{r.status_code}")
        resp = r.json()
        prompt_tokens = resp.get("prompt_eval_count") or 0
        self.last_usage = {"prompt_tokens": prompt_tokens, "output_tokens": resp.get("eval_count")}
        with self._usage_lock:
            self.calls += 1
            self._count_usage(schema.__name__, resp, prompt_tokens)
        if prompt_tokens >= num_ctx - num_predict:
            raise PromptTooLong(
                f"prompt too long ({prompt_tokens} tokens, num_ctx={num_ctx}); use smaller chunks"
            )
        if resp.get("done_reason", "stop") == "length":
            raise InferenceError(f"output hit the {num_predict}-token cap (likely repetition); retry or use a larger model")
        try:
            return schema.model_validate_json((resp.get("message") or {}).get("content") or "")
        except ValueError as exc:
            raise InferenceError("model returned invalid JSON") from exc

    def _count_usage(self, schema_name: str, resp: dict, prompt_tokens: int) -> None:
        u = self.usage.setdefault(schema_name, Counter())
        u["calls"] += 1
        u["prompt_tokens"] += prompt_tokens
        u["output_tokens"] += resp.get("eval_count") or 0
        for key in ("load_duration", "prompt_eval_duration", "eval_duration", "total_duration"):
            u[key.replace("_duration", "_s")] += (resp.get(key) or 0) / 1e9


# Context budget (in items per LLM call): local models get chunked + merged.
CHUNK_SIZE = 60
