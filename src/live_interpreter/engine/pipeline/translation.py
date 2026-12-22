"""Ordered translation queue of one stream: one request at a time, in segment order."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable

from live_interpreter.engine.ports import (
    FINISH_S,
    SegmentPair,
    Translator,
    TranslatorUnavailable,
)
from live_interpreter.protocol import Translation, TranslationDelta

CONTEXT_PAIRS = 2
SUMMARY_SAMPLES = 4096  # recent request times kept for the stream summary
PROBE_INTERVAL_S = 2.0
KEEP_LOADED_S = 240.0  # Ollama unloads a model after 5 minutes without a request


class TranslationBackend:
    """The loaded translator of the engine, shared by all streams, and whether its server
    answers; while it does not, a background check looks again every few seconds."""

    def __init__(self, translator: Translator, limit_s: float) -> None:
        self.translator = translator
        self.limit_s = limit_s  # from the final event to the first words or the translation
        self.available = False
        self._probe: asyncio.Task[None] | None = None

    async def _answers(self) -> bool:
        try:
            return await self.translator.available()
        except Exception:
            return False

    async def check(self) -> None:
        self.available = await self._answers()
        if not self.available:
            self.lost()

    def lost(self) -> None:
        self.available = False
        if self._probe is None or self._probe.done():
            self._probe = asyncio.create_task(self._watch())

    async def _watch(self) -> None:
        while not self.available:
            await asyncio.sleep(PROBE_INTERVAL_S)
            self.available = await self._answers()


class TranslationQueue:
    def __init__(
        self,
        backend: TranslationBackend | None,
        send: Callable[[Translation | TranslationDelta], Awaitable[None]],
        times: list[float],
    ) -> None:
        self.backend = backend
        self.send = send
        self.times = times  # seconds per request, read by the stats event
        self.recent: deque[float] = deque(maxlen=SUMMARY_SAMPLES)
        self.failures = 0
        self.queue: asyncio.Queue[tuple[int, str, float] | None] = asyncio.Queue()
        self.pending: deque[int] = deque()  # segments without a translation event yet
        self.context: deque[SegmentPair] = deque(maxlen=CONTEXT_PAIRS)
        self.task = asyncio.create_task(self._run())

    def put(self, seg: int, text: str) -> None:
        self.pending.append(seg)
        self.queue.put_nowait((seg, text, time.monotonic()))

    async def _deliver(self, msg: Translation) -> None:
        self.pending.popleft()
        if msg.error:
            self.failures += 1
        await self.send(msg)

    async def _next(self) -> tuple[int, str, float] | None:
        """The next segment. The check keeps the model loaded while nobody speaks."""
        while True:
            try:
                return await asyncio.wait_for(self.queue.get(), KEEP_LOADED_S)
            except TimeoutError:
                if self.backend:
                    await self.backend.check()

    async def _run(self) -> None:
        if self.backend:
            await self.backend.check()  # loads the model if it was unloaded since the last stream
        while (item := await self._next()) is not None:
            seg, text, queued_at = item
            backend = self.backend
            if backend is None or not backend.available:
                await self._deliver(Translation(seg=seg, error="unavailable"))
                continue
            # The limit counts from the final, so a stalled server delays no segment beyond it.
            deadline = queued_at + backend.limit_s
            if time.monotonic() >= deadline:
                await self._deliver(Translation(seg=seg, error="timeout"))
                continue
            limit = asyncio.timeout_at(deadline)  # the event loop runs on time.monotonic()

            async def show(
                words: str,
                seg: int = seg,
                limit: asyncio.Timeout = limit,
                last: float = deadline + FINISH_S,
            ) -> None:
                if self.pending and self.pending[0] == seg:  # not after its translation event
                    limit.reschedule(last)
                    await self.send(TranslationDelta(seg=seg, text=words))

            started = time.perf_counter()
            try:
                async with limit:
                    result = await backend.translator.translate(text, list(self.context), show)
            except TimeoutError:
                await self._deliver(Translation(seg=seg, error="timeout"))
                continue
            except TranslatorUnavailable:
                backend.lost()
                await self._deliver(Translation(seg=seg, error="unavailable"))
                continue
            except Exception as exc:  # any other adapter failure becomes a failed translation
                await self._deliver(Translation(seg=seg, error=f"failed: {type(exc).__name__}"))
                continue
            elapsed = time.perf_counter() - started
            self.times.append(elapsed)
            self.recent.append(elapsed)
            self.context.append(SegmentPair(text, result))
            await self._deliver(Translation(seg=seg, text=result))

    async def finish(self, timeout: float) -> None:
        """Deliver every outstanding translation; past the timeout, report the rest as failed."""
        self.queue.put_nowait(None)
        try:
            await asyncio.wait_for(self.task, max(timeout, 0))
        except TimeoutError:
            while self.pending:
                await self._deliver(Translation(seg=self.pending[0], error="stop_timeout"))

    def cancel(self) -> None:
        self.task.cancel()
