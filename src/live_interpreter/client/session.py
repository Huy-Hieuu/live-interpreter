"""Sessions: SessionController (sources -> links -> events -> sinks such as the console, the
transcript store and the caption view) and Session, which adds the transcript files."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import sys
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from live_interpreter.config import Config, redact
from live_interpreter.protocol import EngineInfo, Final, Gap, Message, Translation

from .audio import AudioError, AudioSource
from .audio.file import FileSource
from .audio.mic import MicSource
from .audio.source import SessionClock
from .audio.tap import TapSource, helper_path, resolve_app
from .copilot.runner import Copilot
from .endpoints import EndpointError, EnginePool
from .link import Connected, EngineLink, LinkError
from .metrics import SessionMetrics
from .status import Status
from .transcript import history
from .transcript.journal import SessionWriter
from .transcript.model import (
    EngineRecord,
    GapRecord,
    SegmentRecord,
    SessionInfo,
    TranslationRecord,
    default_title,
    new_session_id,
)

SUGGESTIONS = "copilot.jsonl"  # what the copilot showed, beside the transcript
LOG_TEXT_WARNING = "warning: debug.log_text is on; session text is written to the engine log"


class SessionError(Exception):
    """The session cannot continue; the message says why."""


class SessionSink(Protocol):
    def on_engine(self, from_ms: int, endpoint: str, info: EngineInfo) -> None:
        """An engine starts to be used at `from_ms` on the session timeline."""
        ...

    def on_event(self, source: str, msg: Message) -> None:
        """An engine event with its session segment identifier, or a gap."""
        ...

    def on_status(self, text: str) -> None:
        """A notice for the user, such as a capture warning."""
        ...

    def on_state(self, status: Status) -> None: ...


class TranscriptRecorder:
    """Journals every final, translation, gap and engine change as it arrives."""

    def __init__(self, writer: SessionWriter) -> None:
        self.writer = writer

    def on_engine(self, from_ms: int, endpoint: str, info: EngineInfo) -> None:
        self.writer.append(
            EngineRecord(
                from_ms,
                redact(endpoint),
                redact(info.profile),
                redact(info.asr),
                redact(info.mt) if info.mt else None,
            )
        )

    def on_event(self, source: str, msg: Message) -> None:
        # shortcut: a failed disk write ends the session with its error; keeping captions
        # running and retrying writes comes with the caption window (section 9).
        if isinstance(msg, Final):
            self.writer.append(SegmentRecord(msg.seg, source, msg.start_ms, msg.end_ms, msg.text))
        elif isinstance(msg, Translation):
            self.writer.append(
                TranslationRecord(msg.seg, msg.text, redact(msg.error) if msg.error else None)
            )
        elif isinstance(msg, Gap):
            self.writer.append(GapRecord(source, msg.start_ms, msg.end_ms, msg.reason))

    def on_status(self, text: str) -> None:
        pass

    def on_state(self, status: Status) -> None:
        pass


class SessionController:
    def __init__(
        self,
        config: Config,
        config_path: Path | None,
        sources: Sequence[AudioSource],
        sinks: Sequence[SessionSink],
        fast: bool = False,
    ) -> None:
        self.config = config
        self.config_path = config_path
        self.sources = sources
        self.sinks = sinks
        self.fast = fast
        self._engine: tuple[str, EngineInfo] | None = None
        self.pool: EnginePool | None = None
        # called after each frame is handed to its link, with the source and frame end
        self.on_audio: Callable[[str, int], None] = lambda source, end_ms: None

    def stop(self) -> None:
        """End the session in order: sources stop, links deliver what is pending to the
        engine in use, then close. Without an engine, the pending audio becomes a gap."""
        for source in self.sources:
            source.stop()
        if self.pool:
            self.pool.stop()

    def _status(self, text: str) -> None:
        for sink in self.sinks:
            sink.on_status(text)

    def _state(self, status: Status) -> None:
        for sink in self.sinks:
            sink.on_state(status)

    async def run(self) -> None:
        next_id = itertools.count(1).__next__  # segment identifiers across all sources
        self._state(Status("starting"))
        if self.config.log_text:
            self._status(LOG_TEXT_WARNING)
        try:
            async with EnginePool(self.config, self.config_path, self._state) as pool:
                self.pool = pool
                await pool.start()
                async with asyncio.TaskGroup() as tasks:
                    for source in self.sources:
                        link = EngineLink(pool, next_id, fast=self.fast)
                        tasks.create_task(self._pump(source, link))
                        tasks.create_task(link.run())
                        tasks.create_task(self._forward(source.name, link))
        except* (EndpointError, LinkError, AudioError, OSError) as group:
            message = str(group.exceptions[0])
            self._state(Status("error", detail=message))
            raise SessionError(message) from None
        self._state(Status("stopped"))

    async def _pump(self, source: AudioSource, link: EngineLink) -> None:
        try:
            async for frame in source.frames():
                await link.put(frame)
                self.on_audio(source.name, frame.end_ms)
        finally:
            link.finish()

    async def _forward(self, source: str, link: EngineLink) -> None:
        async for msg in link.events():
            if isinstance(msg, Connected):
                # one record per engine change, not per stream or per source
                if self._engine != (msg.endpoint, msg.engine):
                    self._engine = (msg.endpoint, msg.engine)
                    for sink in self.sinks:
                        sink.on_engine(msg.offset_ms, msg.endpoint, msg.engine)
                continue
            for sink in self.sinks:
                sink.on_event(source, msg)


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


def session_sources(
    config: Config, file: Path | None, fast: bool, status: Callable[[str], None]
) -> list[AudioSource]:
    """A file, or live capture; raises AudioError when neither can start."""
    return [FileSource(file, fast=fast)] if file else live_sources(config, status)


def describe(source: AudioSource) -> dict[str, str]:
    app = source.app if isinstance(source, TapSource) else None
    return {"source": source.name, "name": app[1]} if app else {"source": source.name}


def recover_sessions(config: Config, status: Callable[[str], None]) -> None:
    """Finish the sessions a crashed client left open."""
    for session_id in history.recover_all(history.sessions_dir(config.data_dir)):
        status(f"recovered unfinished session {session_id}")


class Session:
    """One session from start to stop: the controller and the transcript it writes."""

    def __init__(
        self,
        config: Config,
        config_path: Path | None,
        sources: Sequence[AudioSource],
        sinks: Sequence[SessionSink],
        title: str | None = None,
        fast: bool = False,
        copilot: Copilot | None = None,
    ) -> None:
        started_at = datetime.now().astimezone()
        info = SessionInfo(
            id=new_session_id(started_at),
            title=title or default_title(started_at),
            started_at=started_at,
            sources=[describe(source) for source in sources],
        )
        self.writer = SessionWriter(history.sessions_dir(config.data_dir), info)
        recorder = TranscriptRecorder(self.writer)
        self.metrics = SessionMetrics()
        self.copilot = copilot
        all_sinks = [*sinks, recorder, self.metrics, *([copilot] if copilot else [])]
        self.controller = SessionController(config, config_path, sources, all_sinks, fast=fast)
        self.controller.on_audio = self.metrics.audio

    async def run(self) -> None:
        """Run until the sources end or `stop` is called; raises SessionError."""
        if self.copilot is None:
            return await self.controller.run()
        await self.copilot.start(self._suggested)
        try:
            await self.controller.run()
        finally:
            await self.copilot.aclose()
            self.metrics.copilot = self.copilot.report()

    def _suggested(self, entry: dict[str, Any]) -> None:
        # Losing this file must not cost him the suggestion. The directory exists, because a
        # suggestion follows a final.
        with contextlib.suppress(OSError), (self.writer.directory / SUGGESTIONS).open("a") as file:
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def stop(self) -> None:
        self.controller.stop()

    def finish(self) -> Path | None:
        """Finalise the transcript and write its exports; the Markdown file, or None when
        nothing was recognised and nothing was kept."""
        directory = self.writer.finish(datetime.now().astimezone())
        if directory is None:
            return None
        self.metrics.write(directory)
        markdown, _ = history.write_exports(directory)
        return markdown
