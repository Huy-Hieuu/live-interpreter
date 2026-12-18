"""`li start --no-ui`: run one session in the terminal, printing events as lines."""

from __future__ import annotations

import asyncio
import signal
import sys
from datetime import datetime
from pathlib import Path
from typing import TextIO

from live_interpreter.config import Config
from live_interpreter.protocol import EngineInfo, Final, Gap, Message, Partial, Translation

from .audio import AudioError
from .audio.file import FileSource
from .session import SessionController, SessionError, TranscriptRecorder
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


def run_headless(
    config: Config, config_path: Path | None, file: Path, fast: bool, title: str | None
) -> int:
    try:
        source = FileSource(file, fast=fast)
    except AudioError as exc:
        print(f"li: {exc}", file=sys.stderr)
        return 2
    printer = ConsolePrinter()
    sessions = history.sessions_dir(config.data_dir)
    for session_id in history.recover_all(sessions):
        printer.on_status(f"recovered unfinished session {session_id}")

    started_at = datetime.now().astimezone()
    info = SessionInfo(
        id=new_session_id(started_at),
        title=title or default_title(started_at),
        started_at=started_at,
        sources=[{"source": source.name}],
    )
    writer = SessionWriter(sessions, info)
    sinks = [printer, TranscriptRecorder(writer)]
    controller = SessionController(config, config_path, [source], sinks, fast=fast)

    async def main() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, controller.stop)  # stop in order, keep the transcript
        await controller.run()

    status = 0
    try:
        asyncio.run(main())
    except SessionError as exc:
        printer.on_status(str(exc))
        status = 1
    # Whatever happened, keep what was received.
    directory = writer.finish(datetime.now().astimezone())
    if directory is None:
        printer.on_status("no speech was recognised; nothing was saved")
    else:
        markdown, _ = history.write_exports(directory)
        printer.on_status(f"transcript saved: {markdown}")
    return status
