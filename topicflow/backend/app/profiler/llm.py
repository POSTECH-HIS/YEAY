"""Local LLM client for interest inference (Ollama on this server only).

Ported from feat/interest-profiler (`inference/client.py`). The hosted providers (OpenAI, Anthropic) of the original
were removed on purpose: YouTube titles are personal data and every model call of this project stays on the lab
server (CLAUDE.md, docs/ARCHITECTURE.md §8). The pipeline depends on the `InterestLLM` protocol, so tests use a fake.

Talks to Ollama's /api/chat with httpx (synchronous: the pipeline runs in a worker thread, see usermodel/service.py)
instead of the `ollama` package, so the backend needs no extra dependency.
"""
from __future__ import annotations

import json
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


class OutputCapped(InferenceError):
    """The answer hit num_predict (a list too long for one call, or decoding stuck in a repetition loop)."""


class InvalidOutput(InferenceError):
    """The answer is not valid JSON for the schema."""


# answers that may come out right with smaller input (pipeline: split the call) or another sampling (one retry)
UNFIT_ANSWER = (PromptTooLong, OutputCapped, InvalidOutput)


class Cancelled(InferenceError):
    """The build was cancelled (slot deleted / data erased) between two calls."""


class Preempted(Exception):
    """A higher-priority user of the machine (a live conversation) needs it: the call was dropped mid-answer and is
    asked again later. Not an inference error: nothing of the dropped answer is used or cached."""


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
        # a whole-track list of 25 interests (the schema cap) measured 7.2k characters of Korean JSON on real sample 2,
        # right at 4,096 tokens: 2 of 3 builds failed with done_reason=length (2026-11-19). The prompt (<= 60 items)
        # stays far below 12288 - 6144, so the larger budget costs nothing unless the answer needs it.
        "LLMInterestList": (12288, 6144),
    }

    # one retry with other sampling for short answers that came out invalid / looped (the same request at
    # temperature 0 repeats the same answer); long list answers are split by the pipeline instead
    RETRY_SCHEMAS = {"LLMDescription", "LLMCategory", "LLMPersonKind", "LLMCulture", "LLMAliases", "LLMSameEntity",
                     "LLMTopicSupport", "LLMCandidateList"}
    RETRY_OPTIONS = {"temperature": 0.4, "seed": 7}

    def __init__(self, base_url: str, model: str = DEFAULT_OLLAMA_MODEL, think: bool = False, timeout: float = 900.0,
                 transport: httpx.BaseTransport | None = None, cancel: threading.Event | None = None,
                 concurrency: int = 1, activity=None):
        self.base_url = base_url.rstrip("/")
        # independent calls the pipeline may have in flight at once (pipeline.CountingLLM.map); only useful when the
        # Ollama instance decodes several requests together (OLLAMA_NUM_PARALLEL >= concurrency), else they queue
        self.concurrency = max(1, concurrency)
        self.model_id = model
        self.think = think
        self.timeout = timeout
        self.transport = transport
        self.cancel = cancel or threading.Event()
        # activity(tokens) is called while an answer streams in (the build's heartbeat; never sees content)
        self.activity = activity
        # yield_to() -> True drops the call in flight (Preempted): set by the build's scheduler (live conversation)
        self.yield_to = None
        self.retries: Counter = Counter()  # per error kind: retried answers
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
        try:
            return self._infer_once(system, user, schema, {})
        except (OutputCapped, InvalidOutput) as exc:
            if schema.__name__ not in self.RETRY_SCHEMAS:
                raise
            with self._usage_lock:
                self.retries[type(exc).__name__] += 1
            return self._infer_once(system, user, schema, self.RETRY_OPTIONS)

    def _infer_once(self, system: str, user: str, schema: type[BaseModel], extra: dict) -> BaseModel:
        if self.cancel.is_set():
            raise Cancelled("cancelled")
        # num_predict is a hard cap: small models can loop under constrained decoding.
        num_ctx, num_predict = self.BUDGETS.get(schema.__name__, (12288, 4096))
        body = {
            "model": self.model_id,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "format": _cap_arrays(schema.model_json_schema(), ARRAY_CAPS.get(schema.__name__, {})),
            "options": {"num_ctx": num_ctx, "num_predict": num_predict, "temperature": 0, **extra},
            "think": self.think,
            # streamed: the build sees tokens arrive (heartbeat), and a cancel closes the connection, which makes
            # Ollama stop generating instead of finishing a long answer nobody will read
            "stream": True,
        }
        content: list[str] = []
        resp: dict = {}
        tokens = 0
        try:
            with httpx.Client(timeout=self.timeout, transport=self.transport) as http:
                with http.stream("POST", f"{self.base_url}/api/chat", json=body) as r:
                    if r.status_code != 200:
                        raise LLMUnavailable(f"http_{r.status_code}")
                    for line in r.iter_lines():
                        if self.cancel.is_set():  # leaving the block closes the stream: generation stops
                            raise Cancelled("cancelled")
                        if self.yield_to is not None and tokens % 8 == 0 and self.yield_to():
                            raise Preempted()
                        if not line.strip():
                            continue
                        part = json.loads(line)
                        piece = (part.get("message") or {}).get("content") or ""
                        if piece:
                            content.append(piece)
                            tokens += 1
                            if self.activity is not None:
                                self.activity(tokens)
                        resp = part
        except httpx.HTTPError as exc:
            raise LLMUnavailable(type(exc).__name__) from None
        except json.JSONDecodeError:
            raise LLMUnavailable("bad_stream") from None
        if self.cancel.is_set():  # cancelled while the call ran: nothing of it may be written (slot being deleted)
            raise Cancelled("cancelled")
        if resp.get("error"):
            raise LLMUnavailable("ollama_error")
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
            raise OutputCapped(f"output hit the {num_predict}-token cap (likely repetition); retry or use a larger model")
        try:
            return schema.model_validate_json("".join(content))
        except ValueError as exc:
            raise InvalidOutput("model returned invalid JSON") from exc

    def unload(self) -> None:
        """Asks Ollama to drop this model from memory now (keep_alive 0), so a live voice stack sharing the GPU gets the
        VRAM back; the next call loads it again (8-9 s measured on this server). Best effort."""
        try:
            with httpx.Client(timeout=10, transport=self.transport) as http:
                http.post(f"{self.base_url}/api/generate", json={"model": self.model_id, "keep_alive": 0})
        except httpx.HTTPError:
            pass

    def _count_usage(self, schema_name: str, resp: dict, prompt_tokens: int) -> None:
        u = self.usage.setdefault(schema_name, Counter())
        u["calls"] += 1
        u["prompt_tokens"] += prompt_tokens
        u["output_tokens"] += resp.get("eval_count") or 0
        for key in ("load_duration", "prompt_eval_duration", "eval_duration", "total_duration"):
            u[key.replace("_duration", "_s")] += (resp.get(key) or 0) / 1e9


# Context budget (in items per LLM call): local models get chunked + merged.
CHUNK_SIZE = 60
