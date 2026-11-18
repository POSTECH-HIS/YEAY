"""LLM client. The pipeline depends on the `InterestLLM` protocol, so tests use a
fake and the provider can be swapped without touching pipeline code."""
from __future__ import annotations

import os
from typing import Protocol

import anthropic

from pydantic import BaseModel

from yeay_profiler.inference.schema import LLMInterestList

DEFAULT_MODEL = "claude-opus-5-5"


class InferenceError(RuntimeError):
    pass


class PromptTooLong(InferenceError):
    """The input doesn't fit the local model's context; the pipeline splits and retries."""


class InterestLLM(Protocol):
    model_id: str

    def infer(self, system: str, user: str, schema: type[BaseModel] = LLMInterestList) -> BaseModel: ...


class ClaudeInterestLLM:
    def __init__(
        self,
        client: anthropic.Anthropic | None = None,
        model: str = DEFAULT_MODEL,
        effort: str = "high",
        max_tokens: int = 16000,
    ):
        # Credentials come from ANTHROPIC_API_KEY (loaded from .env by the caller).
        self.client = client or anthropic.Anthropic()
        self.model_id = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.last_usage = None

    def infer(self, system: str, user: str, schema: type[BaseModel] = LLMInterestList) -> BaseModel:
        resp = self.client.beta.messages.parse(
            model=self.model_id,
            max_tokens=self.max_tokens,
            # Opus 5.5 defaults to "medium"; interest inference is judgement-heavy.
            output_config={"effort": self.effort},
            # If a safety classifier declines (unlikely here), retry on a fallback model in the same call.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=schema,
        )
        self.last_usage = resp.usage
        if resp.stop_reason == "refusal":
            cat = resp.stop_details.category if resp.stop_details else None
            raise InferenceError(f"model declined the request (category={cat})")
        if resp.stop_reason == "max_tokens":
            raise InferenceError("output hit max_tokens; raise max_tokens or reduce input")
        if resp.parsed_output is None:
            raise InferenceError(f"no structured output (stop_reason={resp.stop_reason})")
        return resp.parsed_output


DEFAULT_OPENAI_MODEL = "gpt-5"


class OpenAIInterestLLM:
    """OpenAI Responses API with Pydantic structured outputs."""

    def __init__(self, client=None, model: str | None = None, effort: str = "medium",
                 max_output_tokens: int = 32000):
        import openai  # imported lazily so the Claude path doesn't need it

        self.client = client or openai.OpenAI()  # reads OPENAI_API_KEY
        self.model_id = model or os.getenv("OPENAI_MODEL") or DEFAULT_OPENAI_MODEL
        self.effort = effort
        self.max_output_tokens = max_output_tokens  # includes reasoning tokens
        self.last_usage = None

    def infer(self, system: str, user: str, schema: type[BaseModel] = LLMInterestList) -> BaseModel:
        resp = self.client.responses.parse(
            model=self.model_id,
            instructions=system,
            input=user,
            text_format=schema,
            reasoning={"effort": self.effort},
            max_output_tokens=self.max_output_tokens,
        )
        self.last_usage = resp.usage
        if resp.status == "incomplete":
            reason = resp.incomplete_details.reason if resp.incomplete_details else None
            raise InferenceError(f"response incomplete ({reason}); raise max_output_tokens or reduce input")
        for item in resp.output:
            for part in getattr(item, "content", None) or []:
                if getattr(part, "type", None) == "refusal":
                    raise InferenceError(f"model declined the request: {part.refusal}")
        if resp.output_parsed is None:
            raise InferenceError(f"no structured output (status={resp.status})")
        return resp.output_parsed


DEFAULT_OLLAMA_MODEL = "qwen3:8b"

# Array caps enforced by Ollama's grammar-constrained decoding. Small models
# under constrained decoding tend to degenerate into enumerating IDs
# ("c25", "c26", ... "c60"); a maxItems cap makes that impossible. Applied only
# to the local provider's schema, since hosted structured-output APIs differ
# in which JSON-schema keywords they accept.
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
        "LLMInterestList": (12288, 4096),
    }

    def __init__(self, client=None, model: str | None = None, think: bool = False, timeout: float = 900.0):
        import ollama

        self.client = client or ollama.Client(host=os.getenv("OLLAMA_HOST"), timeout=timeout)
        self.model_id = model or os.getenv("OLLAMA_MODEL") or DEFAULT_OLLAMA_MODEL
        self.think = think
        self.last_usage = None

    @property
    def cache_id(self) -> str:
        """Cache key component: thinking on/off produces different outputs."""
        return self.model_id + ("+think" if self.think else "")

    def infer(self, system: str, user: str, schema: type[BaseModel] = LLMInterestList) -> BaseModel:
        # num_predict is a hard cap: small models can loop under constrained decoding.
        num_ctx, num_predict = self.BUDGETS.get(schema.__name__, (12288, 4096))
        resp = self.client.chat(
            model=self.model_id,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            format=_cap_arrays(schema.model_json_schema(), ARRAY_CAPS.get(schema.__name__, {})),
            options={"num_ctx": num_ctx, "num_predict": num_predict, "temperature": 0},
            think=self.think,
        )
        prompt_tokens = getattr(resp, "prompt_eval_count", None) or 0
        self.last_usage = {"prompt_tokens": prompt_tokens, "output_tokens": getattr(resp, "eval_count", None)}
        if prompt_tokens >= num_ctx - num_predict:
            raise PromptTooLong(
                f"prompt too long ({prompt_tokens} tokens, num_ctx={num_ctx}); use smaller chunks"
            )
        if getattr(resp, "done_reason", "stop") == "length":
            raise InferenceError(f"output hit the {num_predict}-token cap (likely repetition); retry or use a larger model")
        try:
            return schema.model_validate_json(resp.message.content)
        except ValueError as exc:
            raise InferenceError(f"model returned invalid JSON: {exc}") from exc


# Context budget (in items per LLM call) per provider. Hosted models take the
# whole input at once; local models get chunked + merged.
CHUNK_SIZE = {"openai": None, "anthropic": None, "ollama": 60}


def make_llm(provider: str | None = None) -> tuple[InterestLLM, int | None]:
    """Pick a provider: LLM_PROVIDER env, else whichever API key is present
    (OpenAI, then Anthropic), else the local Ollama model.

    Returns (llm, chunk_size)."""
    provider = (provider or os.getenv("LLM_PROVIDER") or "").lower()
    if not provider:
        if os.getenv("OPENAI_API_KEY"):
            provider = "openai"
        elif os.getenv("ANTHROPIC_API_KEY"):
            provider = "anthropic"
        else:
            provider = "ollama"
    if provider == "claude":
        provider = "anthropic"
    if provider == "openai":
        return OpenAIInterestLLM(), CHUNK_SIZE[provider]
    if provider == "anthropic":
        return ClaudeInterestLLM(), CHUNK_SIZE[provider]
    if provider == "ollama":
        return OllamaInterestLLM(), CHUNK_SIZE[provider]
    raise InferenceError(f"unknown LLM_PROVIDER: {provider}")
