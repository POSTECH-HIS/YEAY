"""Thin async client for a local Ollama server (/api/chat with structured output)."""

import asyncio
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


class OllamaClient:
    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_s: float,
        max_concurrency: int,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.model = model
        self.timeout_s = timeout_s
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
        try:
            await asyncio.wait_for(self._semaphore.acquire(), timeout=self.timeout_s)
        except TimeoutError:
            raise LLMBusy() from None
        try:
            response = await self._http.post(
                "/api/chat",
                json={
                    "model": self.model,
                    "messages": messages,
                    "format": schema,
                    "stream": False,
                    "keep_alive": "15m",
                    "options": options or {},
                },
            )
        except httpx.TimeoutException:
            raise LLMTimeout() from None
        except httpx.HTTPError:
            raise LLMUnavailable() from None
        finally:
            self._semaphore.release()

        if response.status_code != 200:
            raise LLMUnavailable(f"ollama status {response.status_code}")
        try:
            content = response.json()["message"]["content"]
        except (ValueError, KeyError, TypeError):
            raise LLMInvalidOutput("malformed ollama envelope") from None
        if not isinstance(content, str):
            raise LLMInvalidOutput("non-string content")
        return content

    async def health(self) -> str:
        try:
            response = await self._http.get("/api/tags", timeout=2.0)
            names = {m.get("name") for m in response.json().get("models", [])}
        except (httpx.HTTPError, ValueError, AttributeError):
            return "unreachable"
        return "ok" if self.model in names else "model_missing"

    async def aclose(self) -> None:
        await self._http.aclose()
