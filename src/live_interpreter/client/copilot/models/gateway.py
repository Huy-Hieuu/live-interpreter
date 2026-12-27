"""The only way from the copilot to a text model: it holds back every request until the user
has agreed to the recipient, limits requests in time and number, and counts them."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from live_interpreter.client.metrics import percentiles
from live_interpreter.config import Config, redact

from .. import consent
from .base import ModelError, ModelRequest, OnText, TextModel
from .factory import create_model

HOUR_S = 3600.0
WARM_UP_S = 120.0  # a local model may have to be read from the disk first


class AgreementNeeded(ModelError):
    def __init__(self, recipient: str) -> None:
        self.recipient = recipient
        super().__init__(
            f"the copilot needs your agreement to send text to {recipient}; run li copilot check"
        )


class LimitReached(ModelError):
    pass


class Gateway:
    def __init__(
        self, model: TextModel, per_hour: int, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.model = model
        self.recipient = model.recipient
        self.per_hour = per_hour
        self.clock = clock
        self._recent: deque[float] = deque()  # when the requests of the last hour started
        self.requests = 0
        self.failed = 0
        self.cancelled = 0
        self._first_word: list[float] = []
        self._complete: list[float] = []

    def limited(self) -> bool:
        """No request without the user asking for it until older ones are an hour old."""
        while self._recent and self._recent[0] <= self.clock() - HOUR_S:
            self._recent.popleft()
        return len(self._recent) >= self.per_hour

    async def warm_up(self, system: str) -> None:
        try:
            async with asyncio.timeout(WARM_UP_S):
                await self.model.warm_up(system)
        except TimeoutError:
            raise ModelError(f"the model was not ready after {WARM_UP_S:.0f} s") from None

    async def ask(
        self, request: ModelRequest, on_text: OnText | None = None, by_user: bool = False
    ) -> str:
        """The answer; `by_user` when the user asked for it, which the limit never stops."""
        if self.limited() and not by_user:
            raise LimitReached(f"the limit of {self.per_hour} requests per hour is reached")
        started = self.clock()
        self._recent.append(started)
        self.requests += 1
        first = True

        def note(text: str) -> None:
            nonlocal first
            if first:
                first = False
                self._first_word.append(self.clock() - started)
            if on_text:
                on_text(text)

        try:
            async with asyncio.timeout(request.timeout_s):
                answer = await self.model.ask(request, note)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        except TimeoutError:
            self.failed += 1
            raise ModelError(f"no answer within {request.timeout_s:.0f} s") from None
        except ModelError as exc:
            self.failed += 1
            raise ModelError(redact(str(exc))) from None
        self._complete.append(self.clock() - started)
        return answer

    async def aclose(self) -> None:
        await self.model.aclose()

    def report(self) -> dict[str, Any]:
        """For `metrics.json`: numbers only."""
        return {
            "requests": self.requests,
            "failed": self.failed,
            "cancelled": self.cancelled,
            "first_word_ms": percentiles([1000 * s for s in self._first_word]),
            "complete_ms": percentiles([1000 * s for s in self._complete]),
        }


def open_gateway(config: Config, name: str | None = None, per_hour: int | None = None) -> Gateway:
    """The configured model, ready to be asked. Raises SetupError when the configuration
    cannot work and AgreementNeeded before the first use of a recipient."""
    model = create_model(config, name)
    if model.recipient is not None and not consent.agreed(config.data_dir, model.recipient):
        raise AgreementNeeded(model.recipient)
    return Gateway(model, config.copilot.requests_per_hour if per_hour is None else per_hour)
