"""The copilot of one session: opened before the session starts, fed as one of its sinks, and
unable to disturb it."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from live_interpreter.config import Config
from live_interpreter.protocol import EngineInfo, Message

from ..status import Status
from . import consent, notes
from .coach import Coach, View
from .models import ModelError, SetupError, open_gateway


class Copilot:
    """Raises ModelError or NotesError when the configuration cannot work, or when the user has
    not agreed to the recipient."""

    def __init__(self, config: Config, view: View) -> None:
        self.notes = notes.load(config.data_dir, config.copilot.notes)
        self.gateway = open_gateway(config)
        self.on_request = open_gateway(config)  # for his keys, with instructions of its own
        self.view = view
        self.recipient = self.gateway.recipient
        self.problem = ""  # stays for the whole session
        self.coach: Coach | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._warming: asyncio.Task[None] | None = None

    def label(self) -> str:
        """The state for the caption window: who receives the text."""
        if self.problem:
            return f"copilot: {self.problem}"
        where = f"text goes to {self.recipient}" if self.recipient else "stays on this Mac"
        return f"copilot: {where}"

    def summary(self) -> list[str]:
        """What the user should know when the session starts."""
        lines = [consent.notice(self.recipient)]
        lines.append("Your microphone is captured too, so that the copilot knows when you answer.")
        return lines + self.left_out()

    def left_out(self) -> list[str]:
        """The notes that suggestions cannot use."""
        return [f"Notes: {text}" for text in self.notes.left_out()]

    async def start(self, log: Callable[[dict[str, Any]], None]) -> None:
        self._loop = asyncio.get_running_loop()
        self.coach = Coach(self.gateway, self.notes, self.view, log, self.on_request)
        self._warming = asyncio.create_task(self._warm_up(self.coach))

    async def _warm_up(self, coach: Coach) -> None:
        try:  # the one that has to be quick comes last: a local model remembers only one
            await self.on_request.warm_up(coach.request_system)
            await self.gateway.warm_up(coach.system)
        except SetupError as exc:
            self.problem = str(exc)
            self.view.notice(self.label())
        except ModelError as exc:  # each request tries again
            self.view.notice(f"copilot not available: {exc}")

    def call(self, action: Callable[[Coach], None]) -> None:
        """Runs an action of the user in the loop of the session; callable from any thread."""
        if self._loop and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(lambda: self._guarded(action))

    def _guarded(self, action: Callable[[Coach], None]) -> None:
        if self.coach is None:
            return
        try:
            action(self.coach)
        except Exception as exc:  # a mistake here must not end the session
            self.view.notice(f"copilot error: {type(exc).__name__}")

    async def aclose(self) -> None:
        if self._warming:
            self._warming.cancel()
            await asyncio.gather(self._warming, return_exceptions=True)
        try:
            if self.coach:
                await self.coach.aclose()
        except Exception as exc:
            self.view.notice(f"copilot error: {type(exc).__name__}")

    def report(self) -> dict[str, Any]:
        return self.coach.report() if self.coach else {}

    # Session events --------------------------------------------------------------------------

    def on_engine(self, from_ms: int, endpoint: str, info: EngineInfo) -> None:
        pass

    def on_event(self, source: str, msg: Message) -> None:
        self._guarded(lambda coach: coach.on_event(source, msg))

    def on_status(self, text: str) -> None:
        pass

    def on_state(self, status: Status) -> None:
        pass


def open_copilot(config: Config, view: View, status: Callable[[str], None]) -> Copilot | None:
    """The copilot when it is on and can work; otherwise the reason goes to `status` and the
    session runs without it."""
    if not config.copilot.enabled:
        return None
    try:
        return Copilot(config, view)
    except (ModelError, notes.NotesError) as exc:
        status(f"The copilot is off: {exc}")
        return None
