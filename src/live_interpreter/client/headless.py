"""`li start --no-ui`: run one session in the terminal, printing events as lines."""

from __future__ import annotations

import asyncio
import signal
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TextIO

from live_interpreter.config import Config
from live_interpreter.protocol import EngineInfo, Final, Gap, Message, Partial, Translation

from .audio import AudioError, AudioSource
from .audio.file import FileSource
from .audio.mic import MicSource
from .audio.source import SessionClock
from .audio.tap import TapSource, helper_path, resolve_app
from .session import SessionController, SessionError, Status, TranscriptRecorder
from .transcript import history
from .transcript.journal import SessionWriter
from .transcript.model import SessionInfo, clock, default_title, new_session_id


class ConsolePrinter:
    """Events on standard output, one line each; status on standard error."""

    def __init__(self, out: TextIO = sys.stdout, err: TextIO = sys.stderr) -> None:
        self.out = out
        self.err = err

    def _line(self, text: str) -> None:
        print(text, file=self.out, flush=True)

    def on_engine(self, from_ms: int, endpoint: str, info: EngineInfo) -> None:
        mt = info.mt if info.mt_available else "unavailable"
        self.on_status(f"engine {endpoint}: profile {info.profile}, asr {info.asr}, mt {mt}")

    def on_event(self, source: str, msg: Message) -> None:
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
        print(f"li: {text}", file=self.err, flush=True)

    def on_state(self, status: Status) -> None:
        if status.state != "starting":
            self.on_status(status.describe())


def live_sources(config: Config, status: Callable[[str], None]) -> list[AudioSource]:
    """The capture sources of the configuration: system or one application, and the
    microphone when it is on. Raises AudioError when capture cannot start."""
    if sys.platform != "darwin":
        raise AudioError("live capture needs macOS 14.2 or newer; use --file <path>")
    helper = helper_path()
    app = (
        resolve_app(helper, config.source.removeprefix("app:"))
        if config.source != "system"
        else None
    )
    timeline = SessionClock()
    sources: list[AudioSource] = [TapSource(helper, timeline, status, app)]
    if config.mic:
        sources.append(MicSource(timeline))
    return sources


def describe(source: AudioSource) -> dict[str, str]:
    app = source.app if isinstance(source, TapSource) else None
    return {"source": source.name, "name": app[1]} if app else {"source": source.name}


def run_headless(
    config: Config, config_path: Path | None, file: Path | None, fast: bool, title: str | None
) -> int:
    printer = ConsolePrinter()
    try:
        sources = [FileSource(file, fast=fast)] if file else live_sources(config, printer.on_status)
    except AudioError as exc:
        print(f"li: {exc}", file=sys.stderr)
        return 2
    sessions = history.sessions_dir(config.data_dir)
    for session_id in history.recover_all(sessions):
        printer.on_status(f"recovered unfinished session {session_id}")

    started_at = datetime.now().astimezone()
    info = SessionInfo(
        id=new_session_id(started_at),
        title=title or default_title(started_at),
        started_at=started_at,
        sources=[describe(source) for source in sources],
    )
    writer = SessionWriter(sessions, info)
    sinks = [printer, TranscriptRecorder(writer)]
    controller = SessionController(config, config_path, sources, sinks, fast=fast)

    async def main() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, controller.stop)  # stop in order, keep the transcript
        await controller.run()

    status = 0
    try:
        asyncio.run(main())
    except SessionError:  # the printer has shown the reason
        status = 1
    # Whatever happened, keep what was received.
    directory = writer.finish(datetime.now().astimezone())
    if directory is None:
        printer.on_status("no speech was recognised; nothing was saved")
    else:
        markdown, _ = history.write_exports(directory)
        printer.on_status(f"transcript saved: {markdown}")
    return status
