"""Generation traces for the Explorer's research inspector: what was actually executed for one result.

A trace lists, in execution order, the stages that ran (context selection, cache lookup, model calls, validation,
deterministic merging or composition) with their duration and outcome. Skipped stages are recorded only when the
code really skipped them (e.g. a backchannel that carries the evolution state forward without a model call). Every
model request is captured exactly as it is sent: `OllamaClient.chat_json_stats(on_request=...)` hands over the
request body just before the POST, so the inspector never shows a reconstructed prompt. Each attempt also keeps the
raw model output and its schema-validation result.

Privacy: traces contain conversation text (it is in the prompts). They live only in this process's memory, in a
bounded LRU (`TRACE_LIMIT`), are never written to disk or logged, and can be cleared from the dashboard. The request
bodies carry no credentials (the local Ollama API has none) and no endpoint URL. With EXPLORE_TRACE_PROMPTS=false the
stages and timings are kept but prompts and raw outputs are not.
"""

import copy
import time
import uuid
from collections import OrderedDict
from datetime import UTC, datetime
from typing import Any

TRACE_LIMIT = 600  # traces kept in memory (LRU); each holds one result's prompts (a few kB)
RAW_OUTPUT_LIMIT = 8000  # characters of raw model output kept per attempt
ERROR_LIMIT = 6  # validation errors kept per attempt


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def validation_errors(exc: Exception) -> list[dict]:
    """Compact pydantic validation errors (location + type + message); the input values are not repeated."""
    errors = getattr(exc, "errors", None)
    if not callable(errors):
        return [{"type": type(exc).__name__, "msg": str(exc)[:200]}]
    return [{"loc": ".".join(str(x) for x in e.get("loc", ())), "type": e.get("type"), "msg": str(e.get("msg", ""))[:160]}
            for e in errors(include_input=False)[:ERROR_LIMIT]]


class Trace:
    """Execution record of one generation (one result). Built by the service while it runs."""

    def __init__(self, kind: str, run: str | None, capture_prompts: bool = True, **meta: Any):
        self.id = uuid.uuid4().hex[:16]
        self.kind = kind
        self.run = run
        self.capture = capture_prompts
        self.meta = meta
        self.started_at = utc_now()
        self._t0 = time.perf_counter()
        self.stages: list[dict] = []
        self.calls: list[dict] = []

    def stage(self, name: str, status: str, ms: float | None = None, **detail: Any) -> dict:
        """Append an executed stage. `status`: ok | hit | miss | skipped | error | cancelled | invalid | none."""
        entry = {"stage": name, "status": status, "ms": None if ms is None else round(ms, 1), **detail}
        self.stages.append(entry)
        return entry

    def timer(self) -> float:
        return time.perf_counter()

    def since(self, t: float) -> float:
        return (time.perf_counter() - t) * 1000

    # ---- model calls ----

    def call(self, stage: str, prompt_version: str, schema_id: str) -> dict:
        """One logical model call (possibly several attempts). Returns the record the attempts are added to."""
        rec = {"stage": stage, "prompt_version": prompt_version, "schema_id": schema_id, "attempts": []}
        self.calls.append(rec)
        return rec

    def attempt(self, rec: dict, body: dict) -> dict:
        """Called with the exact request body just before it is sent."""
        a: dict[str, Any] = {"n": len(rec["attempts"]) + 1, "sent_at": utc_now(), "model": body.get("model"),
                             "options": copy.deepcopy(body.get("options", {})), "keep_alive": body.get("keep_alive")}
        if self.capture:
            a["request"] = copy.deepcopy(body)
        rec["attempts"].append(a)
        return a

    @staticmethod
    def attempt_result(a: dict, *, ms: float, content: str | None = None, stats: dict | None = None,
                       valid: bool | None = None, errors: list[dict] | None = None, error: str | None = None,
                       capture: bool = True) -> None:
        a["ms"] = round(ms, 1)
        if stats:
            a["stats"] = stats
        if content is not None and capture:
            a["raw_output"] = content[:RAW_OUTPUT_LIMIT]
            a["raw_output_truncated"] = len(content) > RAW_OUTPUT_LIMIT
        if valid is not None:
            a["schema_valid"] = valid
        if errors:
            a["validation_errors"] = errors
        if error:
            a["error"] = error

    # ---- views ----

    def total_ms(self) -> float:
        return round((time.perf_counter() - self._t0) * 1000, 1)

    def summary(self) -> dict:
        """Small view attached to results: stages and per-call attempt counts, no prompt text."""
        return {"id": self.id, "kind": self.kind, "run": self.run, "started_at": self.started_at,
                "total_ms": self.total_ms(), "stages": copy.deepcopy(self.stages),
                "calls": [{"stage": c["stage"], "prompt_version": c["prompt_version"], "schema_id": c["schema_id"],
                           "attempts": len(c["attempts"]),
                           "ms": round(sum(a.get("ms", 0) for a in c["attempts"]), 1)} for c in self.calls],
                "prompts_captured": self.capture}

    def full(self) -> dict:
        return self.summary() | {"meta": copy.deepcopy(self.meta), "calls": copy.deepcopy(self.calls)}


class TraceStore:
    """Bounded, memory-only LRU of finished traces (full detail), looked up by id from the inspector."""

    def __init__(self, limit: int = TRACE_LIMIT):
        self.limit = limit
        self._items: OrderedDict[str, dict] = OrderedDict()

    def put(self, trace: Trace) -> dict:
        full = trace.full()
        self._items[trace.id] = full
        self._items.move_to_end(trace.id)
        while len(self._items) > self.limit:
            self._items.popitem(last=False)
        return trace.summary()

    def get(self, trace_id: str) -> dict | None:
        return self._items.get(trace_id)

    def clear(self) -> int:
        n = len(self._items)
        self._items.clear()
        return n

    def __len__(self) -> int:
        return len(self._items)


class RunRegistry:
    """Fresh-inference runs: an isolated cache namespace per run id, and cancellation. Bounded (oldest forgotten)."""

    LIMIT = 256

    def __init__(self) -> None:
        self._runs: OrderedDict[str, dict] = OrderedDict()

    def touch(self, run: str | None) -> None:
        if not run:
            return
        info = self._runs.setdefault(run, {"created_at": utc_now(), "cancelled": False, "llm_calls": 0})
        self._runs.move_to_end(run)
        while len(self._runs) > self.LIMIT:
            self._runs.popitem(last=False)
        info["last_used_at"] = utc_now()

    def cancel(self, run: str) -> None:
        self.touch(run)
        self._runs[run]["cancelled"] = True

    def cancelled(self, run: str | None) -> bool:
        return bool(run) and self._runs.get(run, {}).get("cancelled", False)

    def count_call(self, run: str | None) -> None:
        if run and run in self._runs:
            self._runs[run]["llm_calls"] += 1

    def info(self, run: str) -> dict | None:
        return None if run not in self._runs else {"run": run, **self._runs[run]}
