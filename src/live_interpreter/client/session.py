"""SessionController: sources -> links -> events -> sinks (console, transcript store, view)."""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from live_interpreter.config import Config
from live_interpreter.protocol import EngineInfo, Final, Gap, Message, Ready, Translation

from .audio import AudioError, AudioSource
from .endpoints import EndpointError, open_endpoint
from .link import EngineLink, LinkError
from .transcript.journal import SessionWriter
from .transcript.model import EngineRecord, GapRecord, SegmentRecord, TranslationRecord


class SessionError(Exception):
    """The session cannot continue; the message says why."""


class SessionSink(Protocol):
    def on_engine(self, from_ms: int, endpoint: str, info: EngineInfo) -> None:
        """An engine starts to be used at `from_ms` on the session timeline."""
        ...

    def on_event(self, source: str, msg: Message) -> None:
        """An engine event with its session segment identifier, or a gap."""
        ...

    def on_status(self, text: str) -> None: ...


class TranscriptRecorder:
    """Journals every final, translation, gap and engine change as it arrives."""

    def __init__(self, writer: SessionWriter) -> None:
        self.writer = writer

    def on_engine(self, from_ms: int, endpoint: str, info: EngineInfo) -> None:
        self.writer.append(EngineRecord(from_ms, endpoint, info.profile, info.asr, info.mt))

    def on_event(self, source: str, msg: Message) -> None:
        # shortcut: a failed disk write ends the session with its error; keeping captions
        # running and retrying writes comes with the caption window (section 9).
        if isinstance(msg, Final):
            self.writer.append(SegmentRecord(msg.seg, source, msg.start_ms, msg.end_ms, msg.text))
        elif isinstance(msg, Translation):
            self.writer.append(TranslationRecord(msg.seg, msg.text, msg.error))
        elif isinstance(msg, Gap):
            self.writer.append(GapRecord(source, msg.start_ms, msg.end_ms, msg.reason))

    def on_status(self, text: str) -> None:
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

    def stop(self) -> None:
        """End the session in order: sources stop, links deliver what is pending, then close."""
        for source in self.sources:
            source.stop()

    def _status(self, text: str) -> None:
        for sink in self.sinks:
            sink.on_status(text)

    async def run(self) -> None:
        next_id = itertools.count(1).__next__  # segment identifiers across all sources
        try:
            async with open_endpoint(self.config, self.config_path) as connection:
                name = connection.endpoint.name
                self._status(f"using engine {name}")
                async with asyncio.TaskGroup() as tasks:
                    for source in self.sources:
                        link = EngineLink(connection.url, connection.token, next_id, fast=self.fast)
                        tasks.create_task(self._pump(source, link))
                        tasks.create_task(link.run())
                        tasks.create_task(self._forward(source.name, name, link))
        except* (EndpointError, LinkError, AudioError, OSError) as group:
            raise SessionError(str(group.exceptions[0])) from None

    async def _pump(self, source: AudioSource, link: EngineLink) -> None:
        try:
            async for frame in source.frames():
                await link.put(frame)
        finally:
            link.finish()

    async def _forward(self, source: str, endpoint: str, link: EngineLink) -> None:
        async for msg in link.events():
            if isinstance(msg, Ready):
                # one record per engine change, not per stream or per source
                if self._engine != (endpoint, msg.engine):
                    self._engine = (endpoint, msg.engine)
                    for sink in self.sinks:
                        sink.on_engine(link.offset_ms, endpoint, msg.engine)
                continue
            for sink in self.sinks:
                sink.on_event(source, msg)
