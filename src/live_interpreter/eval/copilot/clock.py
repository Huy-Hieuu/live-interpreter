"""An event loop that skips waiting time, except while a model is working.

A scenario of three minutes then takes as long as its model requests, and the measured times
still contain the real time of each request.
"""

from __future__ import annotations

import asyncio
import selectors
from collections.abc import Coroutine
from typing import Any

from live_interpreter.client.copilot.models import ModelError, ModelRequest, OnText, TextModel


class _Selector(selectors.DefaultSelector):
    loop: WarpLoop

    def select(self, timeout: float | None = None) -> list[tuple[selectors.SelectorKey, int]]:
        if self.loop.busy or timeout is None or timeout <= 0:
            return super().select(timeout)
        if ready := super().select(0):
            return ready
        self.loop.skipped += timeout
        return []


class WarpLoop(asyncio.SelectorEventLoop):
    def __init__(self) -> None:
        self.busy = 0  # work that needs real time
        self.skipped = 0.0
        selector = _Selector()
        selector.loop = self
        super().__init__(selector)

    def time(self) -> float:
        return super().time() + self.skipped


def run_warped[T](main: Coroutine[Any, Any, T]) -> T:
    with asyncio.Runner(loop_factory=WarpLoop) as runner:
        return runner.run(main)


class TimedModel:
    """Lets the clock run while a request is open, and counts requests."""

    def __init__(self, model: TextModel) -> None:
        self.model = model
        self.recipient = model.recipient
        self.requests = 0
        self.failed = 0
        self.answers: list[str] = []

    async def warm_up(self, system: str) -> None:
        await self.model.warm_up(system)

    async def ask(self, request: ModelRequest, on_text: OnText | None = None) -> str:
        loop = asyncio.get_running_loop()
        assert isinstance(loop, WarpLoop)
        self.requests += 1
        loop.busy += 1
        try:
            answer = await self.model.ask(request, on_text)
            self.answers.append(answer)
            return answer
        except ModelError:
            self.failed += 1
            raise
        finally:
            loop.busy -= 1

    async def aclose(self) -> None:
        await self.model.aclose()
