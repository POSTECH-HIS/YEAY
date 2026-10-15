"""In-process fan-out of committed utterances to downstream consumers (e.g. a future cue engine).

The STT pipeline publishes one UtteranceEvent per final transcript; a text chat simulator can publish the same
schema with source="text". Consumers register an async handler:

    async def on_final_utterance(event: UtteranceEvent) -> None: ...
    bus.subscribe(on_final_utterance)

Speaker revisions of already committed utterances are published separately (subscribe_revisions), so a consumer
can decide how to treat output it produced from the earlier label.

Handlers run as background tasks: a slow or failing consumer never delays or breaks transcription.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from .protocol import SpeakerRevisionEvent, UtteranceEvent

log = logging.getLogger("topicflow.voice")

UtteranceHandler = Callable[[UtteranceEvent], Awaitable[None]]
RevisionHandler = Callable[[SpeakerRevisionEvent], Awaitable[None]]


class UtteranceBus:
    def __init__(self) -> None:
        self._handlers: list[UtteranceHandler] = []
        self._revision_handlers: list[RevisionHandler] = []
        self._tasks: set[asyncio.Task] = set()

    def subscribe(self, handler: UtteranceHandler) -> Callable[[], None]:
        self._handlers.append(handler)
        return lambda: self._handlers.remove(handler)

    def subscribe_revisions(self, handler: RevisionHandler) -> Callable[[], None]:
        self._revision_handlers.append(handler)
        return lambda: self._revision_handlers.remove(handler)

    def publish(self, event: UtteranceEvent) -> None:
        self._fan_out(self._handlers, event)

    def publish_revision(self, event: SpeakerRevisionEvent) -> None:
        self._fan_out(self._revision_handlers, event)

    def _fan_out(self, handlers: list, event) -> None:
        for handler in list(handlers):
            task = asyncio.create_task(self._call(handler, event))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _call(self, handler, event) -> None:
        try:
            await handler(event)
        except Exception as exc:  # never log utterance text
            log.warning("utterance handler %s failed: %s", getattr(handler, "__name__", "?"), type(exc).__name__)

    async def drain(self) -> None:
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)


def text_utterance(session_id: str, utterance_id: str, text: str, language: str | None = None, speaker: str | None = None) -> UtteranceEvent:
    """The same event, produced from typed/simulated conversation instead of the microphone."""
    return UtteranceEvent(session_id=session_id, utterance_id=utterance_id, text=text, language=language, source="text", speaker=speaker)
