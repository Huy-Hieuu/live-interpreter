"""Running a session behind a window: its own event loop on its own thread, and sinks that
hand events to the user interface thread. No Qt here."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from pathlib import Path

from live_interpreter.protocol import EngineInfo, Message

from ..session import Session, SessionError, SessionSink, Status

type Post = Callable[[Callable[[], None]], None]
"""Runs a function on the user interface thread; callable from any thread."""


class PostingSink:
    """Passes every call on to a sink that lives on the user interface thread."""

    def __init__(self, target: SessionSink, post: Post) -> None:
        self.target = target
        self.post = post

    def on_engine(self, from_ms: int, endpoint: str, info: EngineInfo) -> None:
        self.post(lambda: self.target.on_engine(from_ms, endpoint, info))

    def on_event(self, source: str, msg: Message) -> None:
        self.post(lambda: self.target.on_event(source, msg))

    def on_status(self, text: str) -> None:
        self.post(lambda: self.target.on_status(text))

    def on_state(self, status: Status) -> None:
        self.post(lambda: self.target.on_state(status))


class SessionThread:
    """Runs a session on its own thread, so the window never waits for engines or disks.

    `on_done(markdown, error)` is called on that thread once the transcript is finalised.
    """

    def __init__(
        self, session: Session, on_done: Callable[[Path | None, str | None], None]
    ) -> None:
        self.session = session
        self.on_done = on_done
        self.thread = threading.Thread(target=self._main, name="session", daemon=True)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop = False

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        """Ask for an orderly stop; callable from any thread."""
        self._stop = True
        if loop := self._loop:
            loop.call_soon_threadsafe(self.session.stop)

    def join(self, timeout: float | None = None) -> None:
        self.thread.join(timeout)

    async def _run(self) -> None:
        self._loop = asyncio.get_running_loop()
        if self._stop:  # asked before the loop existed
            self.session.stop()
        await self.session.run()

    def _main(self) -> None:
        error = None
        try:
            asyncio.run(self._run())
        except SessionError as exc:
            error = str(exc)
        try:
            markdown = self.session.finish()
        except OSError as exc:  # the window must still learn that the session ended
            markdown, error = None, f"the transcript could not be saved: {exc}"
        self.on_done(markdown, error)
