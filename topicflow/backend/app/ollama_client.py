"""Thin async client for a local Ollama server (/api/chat with structured output)."""

import asyncio
import time
from collections.abc import Callable
from typing import Any

import httpx


class LLMError(Exception):
    error_type = "llm_error"


class LLMUnavailable(LLMError):
    error_type = "llm_unavailable"


class LLMTimeout(LLMError):
    error_type = "llm_timeout"


class LLMBusy(LLMError):
    error_type = "llm_busy"


class LLMInvalidOutput(LLMError):
    error_type = "llm_invalid_output"


class LLMCancelled(LLMError):
    """Not sent: the research run that asked for it was cancelled (Explorer Fresh Inference)."""

    error_type = "cancelled"


class OllamaClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_s: float,
        max_concurrency: int,
        transport: httpx.AsyncBaseTransport | None = None,
        keep_alive: str = "15m",
    ):
        self.model = model
        self.timeout_s = timeout_s
        # How long Ollama keeps the model loaded after a request. Ollama takes a duration string ("15m") or a number of
        # seconds (negative = until Ollama stops); a bare numeric string like "-1" is rejected, so send it as a number.
        self.keep_alive: str | int = int(keep_alive) if keep_alive.lstrip("-").isdigit() else keep_alive
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._http = httpx.AsyncClient(
            base_url=base_url,
            timeout=httpx.Timeout(timeout_s, connect=3.0),
            transport=transport,
        )

    async def chat_json(
        self, messages: list[dict[str, str]], schema: dict[str, Any], options: dict[str, Any] | None = None
    ) -> str:
        """Returns the raw JSON string produced by the model (constrained by `schema`)."""
        content, _ = await self.chat_json_stats(messages, schema, options)
        return content

    async def chat_json_stats(
        self, messages: list[dict[str, str]], schema: dict[str, Any], options: dict[str, Any] | None = None,
        on_request: Callable[[dict[str, Any]], None] | None = None,
    ) -> tuple[str, dict[str, int | None]]:
        """Like chat_json, plus Ollama's measured counters: prompt/output token counts and durations (ms).
        `on_request` receives the exact request body before it is sent (research traces); it holds no credentials
        (the local Ollama API has none) and no endpoint URL."""
        body = {
            "model": self.model,
            "messages": messages,
            "format": schema,
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": options or {},
        }
        try:
            await asyncio.wait_for(self._semaphore.acquire(), timeout=self.timeout_s)
        except TimeoutError:
            raise LLMBusy() from None
        try:
            if on_request is not None:
                on_request(body)
            response = await self._http.post("/api/chat", json=body)
        except httpx.TimeoutException:
            raise LLMTimeout() from None
        except httpx.HTTPError:
            raise LLMUnavailable() from None
        finally:
            self._semaphore.release()

        if response.status_code != 200:
            raise LLMUnavailable(f"ollama status {response.status_code}")
        try:
            body = response.json()
            content = body["message"]["content"]
        except (ValueError, KeyError, TypeError):
            raise LLMInvalidOutput("malformed ollama envelope") from None
        if not isinstance(content, str):
            raise LLMInvalidOutput("non-string content")
        ns = lambda k: round(body[k] / 1e6) if isinstance(body.get(k), int) else None  # noqa: E731
        stats = {
            "prompt_tokens": body.get("prompt_eval_count"),
            "output_tokens": body.get("eval_count"),
            "load_ms": ns("load_duration"),
            "prompt_ms": ns("prompt_eval_duration"),
            "generation_ms": ns("eval_duration"),
        }
        return content, stats

    async def load(self, timeout_s: float = 180.0, options: dict[str, Any] | None = None) -> int:
        """Loads the model without generating (empty prompt) and returns the time it took in ms. Used to warm a
        dedicated instance at startup; the first load after an Ollama start can take a minute (CUDA warm-up)."""
        start = time.perf_counter()
        try:
            response = await self._http.post(
                "/api/generate", json={"model": self.model, "keep_alive": self.keep_alive, "options": options or {}},
                timeout=httpx.Timeout(timeout_s, connect=3.0),
            )
        except httpx.TimeoutException:
            raise LLMTimeout() from None
        except httpx.HTTPError:
            raise LLMUnavailable() from None
        if response.status_code != 200:
            raise LLMUnavailable(f"ollama status {response.status_code}")
        return round((time.perf_counter() - start) * 1000)

    async def health(self) -> str:
        try:
            response = await self._http.get("/api/tags", timeout=2.0)
            names = {m.get("name") for m in response.json().get("models", [])}
        except (httpx.HTTPError, ValueError, AttributeError):
            return "unreachable"
        return "ok" if self.model in names else "model_missing"

    async def aclose(self) -> None:
        await self._http.aclose()
