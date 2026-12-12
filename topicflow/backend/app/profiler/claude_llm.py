"""Claude for the interest-profile build (2026-12-02, user decision; opt-in, local stays the default).

Same `InterestLLM` protocol as OllamaInterestLLM (profiler/llm.py), so the pipeline does not change. Picked by the
operator on the dashboard (app/llm_router.py, `profile_choice`); a build reads the choice when it starts.

Privacy: with this client, the watch-history titles, channel names and account records the pipeline puts into its
prompts are sent to Anthropic. The dashboard says so next to the choice. Nothing else of the server changes.

Cost guard: the same daily Claude budget as suggestions (llm_router.SpendLedger). Every answer is priced and charged;
at or over the budget the next call fails with LLMUnavailable("claude_budget") and the build stops with the
"claude_budget" error (the last complete profile stays). A Claude build never silently switches to the local model:
one profile is answered by one model.
"""
from __future__ import annotations

import json
import threading
from collections import Counter
from typing import Callable

from pydantic import BaseModel

from ..llm_router import strict_schema
from .llm import Cancelled, InvalidOutput, LLMUnavailable, OutputCapped
from .schema import LLMInterestList


class ClaudeBudgetExceeded(LLMUnavailable):
    """Today's Claude budget is used up: the build stops (no switch to the local model mid-build)."""


class ClaudeInterestLLM:
    def __init__(self, client, model: str, *, effort: str = "low", max_tokens: int = 16000,
                 charge: Callable[[dict], float] | None = None, over_budget: Callable[[], bool] = lambda: False,
                 reserve: Callable[[int, int], float | None] | None = None, release: Callable[[float], None] | None = None,
                 cancel: threading.Event | None = None, concurrency: int = 4, activity=None):
        self._client = client  # anthropic.Anthropic (synchronous: the pipeline runs in a worker thread)
        self.model_id = model
        self.effort = effort
        self.max_tokens = max_tokens
        self._charge = charge
        self._over_budget = over_budget
        self._reserve, self._release = reserve, release  # hold the most a call can cost while it runs (parallel calls)
        self.cancel = cancel or threading.Event()
        self.concurrency = max(1, concurrency)  # Anthropic serves calls in parallel; the pipeline's map uses this
        self.activity = activity
        self.retries: Counter = Counter()
        self.usage: dict[str, Counter] = {}
        self.calls = 0
        self.usd = 0.0
        self.last_usage = None
        self._lock = threading.Lock()

    @property
    def cache_id(self) -> str:
        return self.model_id  # cached answers are kept per model: a local build never reuses Claude's and vice versa

    def infer(self, system: str, user: str, schema: type[BaseModel] = LLMInterestList) -> BaseModel:
        if self.cancel.is_set():
            raise Cancelled("cancelled")
        if self._over_budget():
            raise ClaudeBudgetExceeded("claude_budget")
        held = 0.0
        if self._reserve is not None:
            held = self._reserve(len(system) + len(user) + len(json.dumps(schema.model_json_schema())), self.max_tokens)
            if held is None:
                raise ClaudeBudgetExceeded("claude_budget")
        try:
            return self._call(system, user, schema)
        finally:
            if held and self._release is not None:
                self._release(held)

    def _call(self, system: str, user: str, schema: type[BaseModel]) -> BaseModel:
        import anthropic

        try:
            response = self._client.messages.create(
                model=self.model_id, max_tokens=self.max_tokens, system=system,
                messages=[{"role": "user", "content": user}],
                output_config={"effort": self.effort,
                               "format": {"type": "json_schema", "schema": strict_schema(schema.model_json_schema())}},
            )
        except anthropic.RateLimitError:
            raise LLMUnavailable("claude_rate_limited") from None
        except anthropic.APITimeoutError:
            raise LLMUnavailable("claude_timeout") from None
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as exc:
            raise LLMUnavailable(f"claude_{type(exc).__name__}") from None
        u = response.usage
        usage = {"input_tokens": u.input_tokens or 0, "output_tokens": u.output_tokens or 0,
                 "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", None) or 0,
                 "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", None) or 0}
        usd = self._charge(usage) if self._charge is not None else 0.0
        with self._lock:
            self.calls += 1
            self.usd += usd
            self.last_usage = {"prompt_tokens": usage["input_tokens"], "output_tokens": usage["output_tokens"]}
            c = self.usage.setdefault(schema.__name__, Counter())
            c["calls"] += 1
            c["prompt_tokens"] += usage["input_tokens"]
            c["output_tokens"] += usage["output_tokens"]
        if self.activity is not None:
            self.activity(usage["output_tokens"])
        if self.cancel.is_set():
            raise Cancelled("cancelled")
        if response.stop_reason == "max_tokens":
            raise OutputCapped("claude answer hit max_tokens")
        if response.stop_reason == "refusal":
            raise InvalidOutput("claude declined")
        text = next((b.text for b in response.content if getattr(b, "type", None) == "text"), None)
        if not isinstance(text, str):
            raise InvalidOutput("claude: no text block")
        try:
            return schema.model_validate_json(text)
        except ValueError as exc:
            raise InvalidOutput("claude returned JSON that does not fit the schema") from exc
