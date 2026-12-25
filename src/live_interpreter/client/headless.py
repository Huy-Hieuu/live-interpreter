"""`li start --no-ui`: run one session in the terminal, printing events as lines."""

from __future__ import annotations

import asyncio
import signal
import sys
from dataclasses import replace
from pathlib import Path
from typing import TextIO

from live_interpreter.config import Config, redact
from live_interpreter.protocol import EngineInfo, Final, Gap, Message, Partial, Translation

from .audio import AudioError
from .audio.mic import HEARD, MicState
from .copilot import recap
from .copilot.models import ModelError
from .copilot.runner import open_copilot
from .session import Session, SessionError, recover_sessions, session_sources
from .status import Status
from .transcript.model import clock


class ConsolePrinter:
    """Events on standard output, one line each (unless `events` is off, as when a window
    shows them); status on standard error."""

    def __init__(
        self, out: TextIO = sys.stdout, err: TextIO = sys.stderr, events: bool = True
    ) -> None:
        self.out = out
        self.err = err
        self.events = events
        self._noticed = ""

    def _line(self, text: str) -> None:
        print(redact(text), file=self.out, flush=True)

    def on_engine(self, from_ms: int, endpoint: str, info: EngineInfo) -> None:
        mt = info.mt if info.mt_available else "unavailable"
        self.on_status(f"engine {endpoint}: profile {info.profile}, asr {info.asr}, mt {mt}")

    def on_event(self, source: str, msg: Message) -> None:
        if not self.events:
            return
        if isinstance(msg, Partial):
            self._line(f"partial #{msg.seg} [{source} {clock(msg.start_ms)}] {msg.text}")
        elif isinstance(msg, Final):
            self._line(f"final #{msg.seg} [{source} {clock(msg.start_ms)}] {msg.text}")
        elif isinstance(msg, Translation):
            text = msg.text if msg.text is not None else f"(not translated: {msg.error})"
            self._line(f"translation #{msg.seg} [{source}] {text}")
        elif isinstance(msg, Gap):
            span = f"{clock(msg.start_ms)}-{clock(msg.end_ms)}"
            self._line(f"gap [{source} {span}] {msg.reason}")

    def on_status(self, text: str) -> None:
        print(redact(f"li: {text}"), file=self.err, flush=True)

    def on_state(self, status: Status) -> None:
        if status.state != "starting":
            self.on_status(status.describe())

    # Copilot ---------------------------------------------------------------------------------

    def show(self, kind: str, say: str, vi: str, why: str) -> None:
        self._line(f"suggestion {say}")
        self.gist(vi, why)

    def gist(self, vi: str, why: str) -> None:
        if vi:
            self._line(f"suggestion meaning {vi}{f' ({why})' if why else ''}")

    def hide(self) -> None:
        self._line("suggestion gone")

    def notice(self, text: str) -> None:
        if text and text != self._noticed:
            self.on_status(text)
        self._noticed = text

    def microphone(self, state: MicState) -> None:
        """Warnings, and the good news once; not every change of the level."""
        if state.warning or state == HEARD:
            self.on_status(state.text)

    def saved(self, markdown: Path | None) -> None:
        if markdown is None:
            self.on_status("no speech was recognised; nothing was saved")
        else:
            self.on_status(f"transcript saved: {markdown}")

    def recap(self, session: Session, markdown: Path | None) -> None:
        """Writes the recap of a session with the copilot; the transcript is already saved."""
        if markdown is None or not session.copilot:
            return
        signal.signal(signal.SIGINT, signal.default_int_handler)  # it ended the session before
        self.on_status("writing the recap; Ctrl+C skips it")
        session_id = markdown.parent.name
        try:
            self.on_status(f"recap saved: {session.recap()}")
            self.on_status(f"a draft message to send: li recap {session_id} --message")
        except KeyboardInterrupt:
            self.on_status(recap.later(session_id, "skipped"))
        except ModelError as exc:
            self.on_status(recap.later(session_id, exc))


def run_headless(
    config: Config, config_path: Path | None, file: Path | None, fast: bool, title: str | None
) -> int:
    printer = ConsolePrinter()
    copilot = open_copilot(config, printer, printer.on_status)
    if copilot:
        config = replace(config, mic=True)
        for line in copilot.summary():
            printer.on_status(line)
    try:
        sources = session_sources(config, file, fast, printer.on_status)
    except AudioError as exc:
        print(f"li: {redact(str(exc))}", file=sys.stderr)
        return 2
    recover_sessions(config, printer.on_status)
    session = Session(
        config, config_path, sources, [printer], title, fast, copilot, printer.microphone
    )

    async def main() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, session.stop)  # stop in order, keep the transcript
        await session.run()

    status = 0
    try:
        asyncio.run(main())
    except SessionError:  # the printer has shown the reason
        status = 1
    # Whatever happened, keep what was received.
    markdown = session.finish()
    printer.saved(markdown)
    printer.recap(session, markdown)
    return status
