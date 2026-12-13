"""Which model answers the recommender's calls: the local Ollama model or, when the operator picks it, Claude (2026-11-30).

  local          qwen3:8b on Ollama (default; nothing leaves the server)
  claude-haiku   Claude Haiku 5.5  ($0.10 / $0.50 per 1M input / output tokens, prompts up to 100K)
  claude-sonnet  Claude Sonnet 5.5 ($2 / $10)

Scope (user decision): the topic suggestions and their reasons (topics/recommender.py, topics/rationale.py) go
through here. Since 2026-12-02 the interest-profile build has its own, separate choice (`profile_choice`, local by
default): a Claude choice there makes the build use profiler/claude_llm.py; the local build keeps profiler/llm.py.

Privacy: with a Claude choice, the recent conversation turns, the offered interest names and (for reasons) channel /
artist names of their evidence are sent to Anthropic. The dashboard says so next to the choice.

Cost guard: every Claude response's token usage is priced and added to today's spend (stored in the session database,
app_state "claude_spend"; the server's local date). At or over the daily budget, or when a Claude call fails, the round
uses the local model instead and the reason is recorded (`last`). Thinking runs at a low effort; max_tokens caps a call.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable

from .ollama_client import LLMBusy, LLMError, LLMInvalidOutput, LLMTimeout, LLMUnavailable

log = logging.getLogger("topicflow.metrics")


@dataclass(frozen=True)
class Choice:
    id: str
    model: str | None  # None = the local model
    label: str
    price_in: float = 0.0  # USD per 1M input tokens
    price_out: float = 0.0  # USD per 1M output tokens (thinking included)


CHOICES: dict[str, Choice] = {c.id: c for c in (
    Choice("local", None, "로컬 qwen3:8b · Local"),
    Choice("claude-haiku", "claude-haiku-5-5", "Claude Haiku 5.5", 0.10, 0.50),
    Choice("claude-sonnet", "claude-sonnet-5-5", "Claude Sonnet 5.5", 2.00, 10.00),
)}
DEFAULT_CHOICE = "local"
STATE_CHOICE = "llm_choice"
STATE_SPEND = "claude_spend"
STATE_PROFILE_CHOICE = "profile_llm_choice"  # the interest-profile build's model (separate from suggestions)

# JSON-schema keywords the structured-output format does not take; pydantic still checks them on our side, so
# ClaudeClient fits each answer to the list / string limits first (fit_to_schema).
_UNSUPPORTED = {"minLength", "maxLength", "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
                "minItems", "maxItems", "uniqueItems", "default", "pattern"}


def strict_schema(schema: Any) -> Any:
    """A pydantic JSON schema in the form Claude's structured output accepts: every object closed
    (additionalProperties false) with all its properties required; length / range constraints removed."""
    if isinstance(schema, list):
        return [strict_schema(x) for x in schema]
    if not isinstance(schema, dict):
        return schema
    out = {k: strict_schema(v) for k, v in schema.items() if k not in _UNSUPPORTED}
    if out.get("type") == "object" or "properties" in out:
        out["additionalProperties"] = False
        out["required"] = list(out.get("properties", {}))
    return out


def fit_to_schema(value: Any, schema: dict, defs: dict | None = None) -> Any:
    """Cuts lists to maxItems and strings to maxLength (at a word boundary when possible), recursively (following $ref / anyOf), so an answer written
    without the limits strict_schema() had to remove still passes the pydantic model they come from. Other
    constraints (numbers, minLength) are left for pydantic to check."""
    if defs is None:
        defs = schema.get("$defs", {})
    if "$ref" in schema:
        schema = defs.get(schema["$ref"].rsplit("/", 1)[-1], {})
    if "anyOf" in schema:
        kind = {dict: "object", list: "array", str: "string"}.get(type(value))
        branch = next((b for b in schema["anyOf"] if kind and (b.get("type") == kind or "$ref" in b)), None)
        return fit_to_schema(value, branch, defs) if branch else value
    if isinstance(value, dict):
        props = schema.get("properties", {})
        return {k: fit_to_schema(v, props[k], defs) if k in props else v for k, v in value.items()}
    if isinstance(value, list):
        if isinstance(schema.get("maxItems"), int):
            value = value[: schema["maxItems"]]
        items = schema.get("items")
        return [fit_to_schema(v, items, defs) for v in value] if isinstance(items, dict) else value
    if isinstance(value, str) and isinstance(schema.get("maxLength"), int):
        return _cut_words(value, schema["maxLength"])
    return value


def _cut_words(text: str, limit: int) -> str:
    """At most `limit` characters, ending on a whole word when a space falls in the second half (a topic cut
    mid-word reads as broken on the cards)."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    if space >= limit // 2:
        cut = cut[:space]
    return cut.rstrip(" ,·-")


def prompt_tokens_upper(chars: int) -> int:
    """A generous upper bound of the input tokens of a prompt of `chars` characters (English runs ~4 characters per token,
    Korean ~1-1.5 tokens per character; message framing added). Only used to reserve budget, never billed."""
    return 2 * chars + 200


def cost_usd(choice: Choice, usage: dict[str, int]) -> float:
    """Price of one call. Cache writes / reads are priced like input here (no prompt caching is requested)."""
    inp = usage.get("input_tokens", 0) + usage.get("cache_creation_input_tokens", 0) + usage.get("cache_read_input_tokens", 0)
    return round(inp * choice.price_in / 1e6 + usage.get("output_tokens", 0) * choice.price_out / 1e6, 6)


class SpendLedger:
    """Today's Claude spend, kept in app_state so a restart does not reset it. `db` needs get_state / set_state."""

    def __init__(self, db, today: Callable[[], date] = date.today):
        self.db = db
        self.today = today
        # add() is a read-modify-write; the Claude profile build charges from several threads at once
        self._lock = threading.RLock()
        self._reserved = 0.0  # in memory: what calls in flight may still cost (reserve / release)

    def _load(self) -> dict:
        try:
            row = json.loads(self.db.get_state(STATE_SPEND) or "{}")
        except ValueError:
            row = {}
        if row.get("date") != self.today().isoformat():
            row = {"date": self.today().isoformat(), "usd": 0.0, "calls": 0, "input_tokens": 0, "output_tokens": 0}
        return row

    def spent(self) -> dict:
        """Today's charged spend plus `reserved_usd`: what calls still in flight may cost at most."""
        with self._lock:
            return {**self._load(), "reserved_usd": round(self._reserved, 6)}

    def reserve(self, usd: float, budget_usd: float) -> bool:
        """Hold the most a call can cost before it starts; False (nothing held) when today's charges plus what calls
        in flight have held would pass the budget. Parallel calls cannot overshoot the daily cap this way."""
        with self._lock:
            if self._load()["usd"] + self._reserved + usd > budget_usd:
                return False
            self._reserved += usd
            return True

    def release(self, usd: float) -> None:
        """Give back a reservation once its call has been charged (or failed without an answer)."""
        with self._lock:
            self._reserved = max(0.0, self._reserved - usd)

    def add(self, usd: float, usage: dict[str, int]) -> None:
        with self._lock:
            row = self._load()
            row["usd"] = round(row["usd"] + usd, 6)
            row["calls"] += 1
            row["input_tokens"] += usage.get("input_tokens", 0)
            row["output_tokens"] += usage.get("output_tokens", 0)
            self.db.set_state(STATE_SPEND, json.dumps(row))


class ClaudeClient:
    """Structured-JSON calls to the Messages API through the official SDK. Errors become the recommender's LLMError
    types, so a failed call is handled like an Ollama failure."""

    def __init__(self, api_key: str, base_url: str, timeout_s: float, max_tokens: int, effort: str,
                 max_concurrency: int = 2, client=None):
        if client is None:
            import anthropic

            client = anthropic.AsyncAnthropic(api_key=api_key, base_url=base_url, timeout=timeout_s, max_retries=1)
        self._client = client
        self.max_tokens = max_tokens
        self.effort = effort
        self.timeout_s = timeout_s
        self._semaphore = asyncio.Semaphore(max_concurrency)

    async def chat_json_stats(self, model: str, messages: list[dict[str, str]], schema: dict) -> tuple[str, dict]:
        import anthropic

        system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
        turns = [{"role": m["role"], "content": m["content"]} for m in messages if m["role"] != "system"]
        try:
            await asyncio.wait_for(self._semaphore.acquire(), timeout=self.timeout_s)
        except TimeoutError:
            raise LLMBusy() from None
        try:
            response = await self._client.messages.create(
                model=model, max_tokens=self.max_tokens, system=system, messages=turns,
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": strict_schema(schema)}},
            )
        except anthropic.APITimeoutError:
            raise LLMTimeout() from None
        except anthropic.RateLimitError:
            raise LLMBusy() from None
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as exc:
            raise LLMUnavailable(f"claude {type(exc).__name__}") from None
        finally:
            self._semaphore.release()
        u = response.usage
        usage = {"input_tokens": u.input_tokens or 0, "output_tokens": u.output_tokens or 0,
                 "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", None) or 0,
                 "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", None) or 0}
        if response.stop_reason in ("refusal", "max_tokens"):
            raise LLMInvalidOutput(f"claude stop_reason {response.stop_reason}", usage)
        text = next((b.text for b in response.content if getattr(b, "type", None) == "text"), None)
        if not isinstance(text, str):
            raise LLMInvalidOutput("claude: no text block", usage)
        try:
            text = json.dumps(fit_to_schema(json.loads(text), schema), ensure_ascii=False)
        except ValueError:
            pass  # not JSON: the caller's validation reports it
        return text, usage

    async def aclose(self) -> None:
        await self._client.close()


@dataclass
class RouteInfo:
    choice: str
    model: str
    usd: float = 0.0
    fallback: str | None = None  # why the local model answered instead of the chosen Claude model
    calls: int = 0
    extra: dict = field(default_factory=dict)


class RoutingClient:
    """The recommender's client: the same chat_json / chat_json_stats as OllamaClient, routed per call."""

    def __init__(self, local, claude: ClaudeClient | None, db, budget_usd: float, ledger: SpendLedger | None = None):
        self.local = local
        self.claude = claude
        self.db = db
        self.budget_usd = budget_usd
        self.ledger = ledger or SpendLedger(db)
        self.last: RouteInfo | None = None

    # ---- the operator's choice (stored, survives restarts) ----

    def choice(self) -> str:
        c = self.db.get_state(STATE_CHOICE) or DEFAULT_CHOICE
        return c if c in CHOICES else DEFAULT_CHOICE

    def choice_problem(self, choice: str) -> str | None:
        """Why `choice` cannot be used now ("unknown_choice", "claude_not_configured"), or None."""
        if choice not in CHOICES:
            return "unknown_choice"
        if CHOICES[choice].model and self.claude is None:
            return "claude_not_configured"
        return None

    def set_choice(self, choice: str) -> None:
        problem = self.choice_problem(choice)
        if problem == "unknown_choice":
            raise ValueError(choice)
        if problem:
            raise ClaudeNotConfigured()
        self.db.set_state(STATE_CHOICE, choice)

    def profile_choice(self) -> str:
        c = self.db.get_state(STATE_PROFILE_CHOICE) or DEFAULT_CHOICE
        return c if c in CHOICES else DEFAULT_CHOICE

    def set_profile_choice(self, choice: str) -> None:
        if choice not in CHOICES:
            raise ValueError(choice)
        if CHOICES[choice].model and self.claude is None:
            raise ClaudeNotConfigured()
        self.db.set_state(STATE_PROFILE_CHOICE, choice)

    def profile_model(self) -> str | None:
        """The Claude model a profile build should use now, or None for the local model."""
        c = CHOICES[self.profile_choice()]
        return c.model if c.model and self.claude is not None else None

    def charge_model(self, model: str, usage: dict) -> float:
        """Price and record one Claude call made outside this router (the profile build)."""
        choice = next(c for c in CHOICES.values() if c.model == model)
        return self._charge(choice, usage)

    def over_budget(self) -> bool:
        return self.ledger.spent()["usd"] >= self.budget_usd

    def reserve_model(self, model: str, input_chars: int, max_tokens: int) -> float | None:
        """Reserve the most one Claude call can cost (prompt_tokens_upper(input_chars) in, max_tokens out); the amount,
        or None when it does not fit in today's budget. Release it with ledger.release() after charging."""
        choice = next(c for c in CHOICES.values() if c.model == model)
        est = cost_usd(choice, {"input_tokens": prompt_tokens_upper(input_chars), "output_tokens": max_tokens})
        return est if self.ledger.reserve(est, self.budget_usd) else None

    @property
    def model(self) -> str:
        """The model the next call is meant for (logs; the one the last call used is in `last`)."""
        c = CHOICES[self.choice()]
        return c.model if c.model and self.claude is not None else self.local.model

    def status(self) -> dict:
        spent = self.ledger.spent()
        return {
            "choice": self.choice(),
            "profile_choice": self.profile_choice(),
            "choices": [{"id": c.id, "label": c.label, "model": c.model or self.local.model, "external": c.model is not None,
                         "price_in": c.price_in, "price_out": c.price_out,
                         "available": c.model is None or self.claude is not None} for c in CHOICES.values()],
            "claude_configured": self.claude is not None,
            "budget_usd": self.budget_usd,
            "spent_today_usd": round(spent["usd"], 4),
            "calls_today": spent["calls"],
            "over_budget": spent["usd"] >= self.budget_usd,
            "last": None if self.last is None else {"model": self.last.model, "usd": self.last.usd, "fallback": self.last.fallback},
        }

    # ---- calls ----

    async def chat_json(self, messages, schema, options=None) -> str:
        content, _ = await self.chat_json_stats(messages, schema, options)
        return content

    async def chat_json_stats(self, messages, schema, options=None) -> tuple[str, dict]:
        choice = CHOICES[self.choice()]
        fallback = None
        if choice.model:
            if self.claude is None:
                fallback = "not_configured"
            elif (held := self.reserve_model(choice.model, sum(len(m["content"]) for m in messages) + len(json.dumps(schema)),
                                             self.claude.max_tokens)) is None:
                fallback = "budget"
            else:
                try:
                    content, usage = await self.claude.chat_json_stats(choice.model, messages, schema)
                except LLMError as exc:
                    if isinstance(exc, LLMInvalidOutput) and len(exc.args) > 1:
                        self._charge(choice, exc.args[1])  # a refused / cut-off answer is billed too
                    fallback = exc.error_type
                else:
                    usd = self._charge(choice, usage)
                finally:
                    self.ledger.release(held)
                if fallback is None:
                    self.last = RouteInfo(choice.id, choice.model, usd, None, 1)
                    return content, {"prompt_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"],
                                     "usd": usd, "model": choice.model}
            log.info(json.dumps({"event": "llm_fallback", "choice": choice.id, "reason": fallback}))
        content, stats = await self.local.chat_json_stats(messages, schema, options)
        self.last = RouteInfo(choice.id, self.local.model, 0.0, fallback, 1)
        return content, stats

    def _charge(self, choice: Choice, usage: dict) -> float:
        usd = cost_usd(choice, usage)
        self.ledger.add(usd, usage)
        log.info(json.dumps({"event": "claude_call", "model": choice.model, "usd": usd,
                             "input_tokens": usage.get("input_tokens"), "output_tokens": usage.get("output_tokens")}))
        return usd

    async def health(self) -> str:
        return await self.local.health()

    async def aclose(self) -> None:
        await self.local.aclose()
        if self.claude is not None:
            await self.claude.aclose()


class ClaudeNotConfigured(Exception):
    """A Claude choice without TOPICFLOW_CLAUDE_API_KEY."""
