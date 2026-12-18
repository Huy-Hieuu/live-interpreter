"""`li start --no-ui`: run one session in the terminal, printing events as lines."""

from __future__ import annotations

import asyncio
import signal
import sys
from pathlib import Path
from typing import TextIO

from live_interpreter.config import Config
from live_interpreter.protocol import EngineInfo, Final, Gap, Message, Partial, Translation

from .audio import AudioError
from .audio.file import FileSource
from .session import SessionController, SessionError


def clock(ms: int) -> str:
    seconds = ms // 1000
    return f"{seconds // 3600:02}:{seconds % 3600 // 60:02}:{seconds % 60:02}"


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


def run_headless(config: Config, config_path: Path | None, file: Path, fast: bool) -> int:
    try:
        source = FileSource(file, fast=fast)
    except AudioError as exc:
        print(f"li: {exc}", file=sys.stderr)
        return 2
    controller = SessionController(config, config_path, [source], [ConsolePrinter()], fast=fast)

    async def main() -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, controller.stop)  # stop in order, keep the transcript
        await controller.run()

    try:
        asyncio.run(main())
    except SessionError as exc:
        print(f"li: {exc}", file=sys.stderr)
        return 1
    return 0
