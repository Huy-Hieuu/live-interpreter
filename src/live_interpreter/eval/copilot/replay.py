"""Plays a scenario to a system and records what it puts on the screen."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from live_interpreter.client.copilot.prompt import FOLLOW
from live_interpreter.protocol import Message

from .scenario import Scenario
from .simulate import arrivals

TAIL_S = 10.0  # after the last word, for answers that are still on their way


@dataclass
class Shown:
    """One suggestion on the screen, in milliseconds of the scenario."""

    at_ms: int
    say: str
    vi: str
    reason: str
    until_ms: int | None = None  # None: still there at the end


class Screen:
    def __init__(self) -> None:
        self.shown: list[Shown] = []
        self.follows: list[Shown] = []
        self.besides: list[Shown] = []  # too late for the labels, but in the list of the app
        self._started = asyncio.get_running_loop().time()

    def now_ms(self) -> int:
        return round((asyncio.get_running_loop().time() - self._started) * 1000)

    def show(self, kind: str, say: str, vi: str = "", why: str = "") -> None:
        self.hide()
        if kind == FOLLOW:  # it does not say that somebody waits, so the labels do not judge it
            self.follows.append(Shown(self.now_ms(), say, vi, why))
            return
        self.shown.append(Shown(self.now_ms(), say, vi, why))

    def gist(self, vi: str, why: str) -> None:
        if self.shown and self.shown[-1].until_ms is None:
            self.shown[-1].vi, self.shown[-1].reason = vi, why

    def notice(self, text: str) -> None:
        pass

    def beside(self, about: str, kind: str, say: str, vi: str, why: str) -> None:
        self.besides.append(Shown(self.now_ms(), say, vi, why))

    def hide(self) -> None:
        if self.shown and self.shown[-1].until_ms is None:
            self.shown[-1].until_ms = self.now_ms()


class System(Protocol):
    """What is measured: it hears both sides and writes on the screen."""

    def on_event(self, source: str, msg: Message) -> None: ...

    async def aclose(self) -> None: ...


type MakeSystem = Callable[[Scenario, Screen], System]


async def replay(scenario: Scenario, make: MakeSystem) -> list[Shown]:
    screen = Screen()
    system = make(scenario, screen)
    try:
        for arrival in arrivals(scenario):
            await asyncio.sleep(max(0.0, (arrival.at_ms - screen.now_ms()) / 1000))
            system.on_event(arrival.source, arrival.msg)
        await asyncio.sleep(TAIL_S)
    finally:
        await system.aclose()
    return screen.shown
