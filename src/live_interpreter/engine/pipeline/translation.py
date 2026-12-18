"""Ordered translation queue of one stream: one request at a time, in segment order."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable

from live_interpreter.engine.ports import SegmentPair, Translator
from live_interpreter.protocol import Translation

CONTEXT_PAIRS = 2
SUMMARY_SAMPLES = 4096  # recent request times kept for the stream summary


class TranslationQueue:
    def __init__(
        self,
        translator: Translator | None,
        send: Callable[[Translation], Awaitable[None]],
        times: list[float],
    ) -> None:
        self.translator = translator
        self.send = send
        self.times = times  # seconds per request, read by the stats event
        self.recent: deque[float] = deque(maxlen=SUMMARY_SAMPLES)
        self.failures = 0
        self.queue: asyncio.Queue[tuple[int, str] | None] = asyncio.Queue()
        self.pending: deque[int] = deque()  # segments without a translation event yet
        self.context: deque[SegmentPair] = deque(maxlen=CONTEXT_PAIRS)
        self.task = asyncio.create_task(self._run())

    def put(self, seg: int, text: str) -> None:
        self.pending.append(seg)
        self.queue.put_nowait((seg, text))

    async def _deliver(self, msg: Translation) -> None:
        self.pending.popleft()
        if msg.error:
            self.failures += 1
        await self.send(msg)

    async def _run(self) -> None:
        while (item := await self.queue.get()) is not None:
            seg, text = item
            if self.translator is None:
                await self._deliver(Translation(seg=seg, error="unavailable"))
                continue
            started = time.perf_counter()
            try:
                result = await self.translator.translate(text, list(self.context))
            except Exception as exc:  # any adapter failure becomes a failed translation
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
