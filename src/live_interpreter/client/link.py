"""EngineLink: one source's streams to the session's engines.

The link keeps every frame after the engine's committed position, up to 60 seconds, in its
replay buffer: it is the send queue, the holding area while no engine is available, and the
replay source after a failover. Engine segment numbers restart with every stream; the link
maps them to session segment identifiers, which increase over the whole session.
"""

from __future__ import annotations

import asyncio
import dataclasses
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

from live_interpreter.config import redact
from live_interpreter.protocol import (
    AUDIO_ENCODING,
    BYTES_PER_SAMPLE,
    CHANNELS,
    PROTOCOL_VERSION,
    SAMPLE_RATE,
    STREAM_PATH,
    AudioFormat,
    Closed,
    EngineInfo,
    Error,
    Final,
    Gap,
    Message,
    Partial,
    ProtocolError,
    Ready,
    Start,
    Stats,
    Stop,
    Translation,
    TranslationDelta,
    decode,
    encode,
)

from .audio import Frame
from .endpoints import Connection, Engines, NoEngine

REPLAY_MS = 60_000
OPEN_TIMEOUT_S = 10
EVENT_TIMEOUT_S = 10  # an engine that sends nothing for this long has failed (stats come every 5 s)
CLOSE_TIMEOUT_S = 2
ENGINE_FAILED = "engine_failed"  # translation error of finals whose translation was lost


class LinkError(Exception):
    """The link cannot continue; the message says why."""


class StreamLost(Exception):
    """The stream ended without the engine closing it in order."""


@dataclass(frozen=True)
class Connected:
    """A stream is open: the endpoint, where it starts on the session timeline, its engine."""

    endpoint: str
    offset_ms: int
    engine: EngineInfo


class FixedEndpoint:
    """One engine and no failover: a failed stream ends the link."""

    def __init__(self, url: str, token: str | None = None) -> None:
        self.connection = Connection("engine", url, token)

    async def current(self) -> Connection:
        return self.connection

    async def failed(self, connection: Connection, reason: str) -> None:
        raise LinkError(f"connection to the engine failed: {reason}")


class EngineLink:
    def __init__(
        self,
        engines: Engines,
        next_id: Callable[[], int],
        translate: bool = True,
        fast: bool = False,
        replay_ms: int = REPLAY_MS,
    ) -> None:
        self.engines = engines
        self.next_id = next_id  # shared by all links of a session
        self.translate = translate
        self.fast = fast  # file input: wait for space instead of dropping audio
        self.replay_ms = replay_ms
        self.buffer: deque[Frame] = deque()
        self.buffered_ms = 0
        self.sent = 0  # frames at the head of the buffer already sent
        self.committed_ms = 0
        self.dropped: tuple[int, int] | None = None  # never-sent audio evicted from the buffer
        self.ended = False
        self.has_input = asyncio.Event()
        self.has_space = asyncio.Event()
        self.queue: asyncio.Queue[Message | Connected | None] = asyncio.Queue()
        self.seg_ids: dict[int, int] = {}
        self.untranslated: list[int] = []  # session ids of finals waiting for a translation
        self.input_end_ms: int | None = None

    # Input -----------------------------------------------------------------------------------

    async def put(self, frame: Frame) -> None:
        if self.input_end_ms is not None and frame.position_ms > self.input_end_ms:
            # The source lost audio, for example while its capture helper restarted.
            gap = Gap(start_ms=self.input_end_ms, end_ms=frame.position_ms, reason="capture")
            self._emit(gap)
        self.input_end_ms = frame.end_ms
        length = frame.end_ms - frame.position_ms
        while self.buffer and self.buffered_ms + length > self.replay_ms:
            if self.fast:
                self.has_space.clear()
                await self.has_space.wait()
            else:
                self._evict()
        self.buffer.append(frame)
        self.buffered_ms += length
        self.has_input.set()

    def finish(self) -> None:
        """No more input: send what is buffered, stop the stream and wait for it to close."""
        self.ended = True
        self.has_input.set()

    def _evict(self) -> None:
        frame = self.buffer.popleft()
        self.buffered_ms -= frame.end_ms - frame.position_ms
        if self.sent:
            self.sent -= 1
        elif self.dropped:
            self.dropped = (self.dropped[0], frame.end_ms)
        else:
            self.dropped = (frame.position_ms, frame.end_ms)

    def _commit(self, committed_ms: int) -> None:
        self.committed_ms = max(self.committed_ms, committed_ms)
        while self.sent and self.buffer[0].end_ms <= self.committed_ms:
            frame = self.buffer.popleft()
            self.buffered_ms -= frame.end_ms - frame.position_ms
            self.sent -= 1
        self.has_space.set()

    # Output ----------------------------------------------------------------------------------

    async def events(self) -> AsyncIterator[Message | Connected]:
        """Engine events with session segment identifiers, gaps of dropped audio, and a
        Connected before the events of each stream."""
        while (msg := await self.queue.get()) is not None:
            yield msg

    def _emit(self, msg: Message | Connected) -> None:
        self.queue.put_nowait(msg)

    def _emit_dropped(self) -> None:
        if self.dropped:
            start, end = self.dropped
            self._emit(Gap(start_ms=start, end_ms=end, reason="replay_overflow"))
            self.dropped = None

    # Streaming -------------------------------------------------------------------------------

    async def run(self) -> None:
        """Stream until the input has ended and an engine has closed the last stream."""
        try:
            while True:
                while self.sent == len(self.buffer) and not self.ended:
                    self.has_input.clear()
                    await self.has_input.wait()
                self._emit_dropped()
                if self.sent == len(self.buffer):
                    return
                try:
                    connection = await self.engines.current()
                except NoEngine:  # stopping while no engine is available
                    self._give_up()
                    return
                self._emit_dropped()  # audio evicted while waiting for an engine
                # A new stream starts at the first unsent frame. This happens at the start,
                # after unsent audio was dropped, which breaks the stream's timeline, and
                # after a failed stream, from the committed position.
                try:
                    if await self._stream(connection, self.buffer[self.sent].position_ms):
                        return
                except (OSError, TimeoutError, WebSocketException, StreamLost) as exc:
                    self._lost()
                    await self.engines.failed(connection, redact(str(exc)) or type(exc).__name__)
        finally:
            self.queue.put_nowait(None)

    def _lost(self) -> None:
        """A stream failed: all audio after its committed position goes to the next stream,
        and the translations it still owed are reported as failed."""
        self.sent = 0
        while self.buffer and self.buffer[0].end_ms <= self.committed_ms:
            frame = self.buffer.popleft()
            self.buffered_ms -= frame.end_ms - frame.position_ms
        if self.buffer and self.buffer[0].position_ms < self.committed_ms:
            first = self.buffer[0]
            cut = (self.committed_ms - first.position_ms) * SAMPLE_RATE // 1000 * BYTES_PER_SAMPLE
            rest = dataclasses.replace(first, position_ms=self.committed_ms, pcm=first.pcm[cut:])
            self.buffer[0] = rest
            self.buffered_ms += (rest.end_ms - rest.position_ms) - (
                first.end_ms - first.position_ms
            )
        for seg in self.untranslated:
            self._emit(Translation(seg=seg, error=ENGINE_FAILED))
        self.untranslated.clear()

    def _give_up(self) -> None:
        """The session stopped while no engine was available: what is left is a gap."""
        if self.buffer:
            end = self.buffer[-1].end_ms
            self._emit(Gap(start_ms=self.buffer[0].position_ms, end_ms=end, reason="no_engine"))
        self.buffer.clear()
        self.buffered_ms = self.sent = 0

    async def _stream(self, connection: Connection, offset_ms: int) -> bool:
        """One stream; True when all input was sent, False when the timeline broke."""
        self.seg_ids = {}
        token = connection.token
        async with connect(
            connection.url.rstrip("/") + STREAM_PATH,
            additional_headers={"Authorization": f"Bearer {token}"} if token else None,
            proxy=None,  # audio goes to the configured engine and nowhere else
            compression=None,
            open_timeout=OPEN_TIMEOUT_S,
            close_timeout=CLOSE_TIMEOUT_S,
        ) as ws:
            await ws.send(
                encode(
                    Start(
                        protocol=PROTOCOL_VERSION,
                        audio=AudioFormat(
                            encoding=AUDIO_ENCODING, sample_rate=SAMPLE_RATE, channels=CHANNELS
                        ),
                        source_lang="en",
                        target_lang="vi",
                        offset_ms=offset_ms,
                        translate=self.translate,
                    )
                )
            )
            ready = await self._next(ws)
            if isinstance(ready, Error):
                raise LinkError(f"the engine refused the stream: {self._describe(ready)}")
            if not isinstance(ready, Ready):
                raise LinkError(f"the engine answered {ready.TYPE} instead of ready")
            self._emit(Connected(connection.endpoint, offset_ms, ready.engine))
            sender = asyncio.create_task(self._send_audio(ws, offset_ms))
            receiver = asyncio.create_task(self._receive(ws))
            try:
                await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
                if receiver.done():
                    receiver.result()  # raises the reason
                    raise StreamLost("the engine closed the stream")
                complete = sender.result()
                await ws.send(encode(Stop()))
                await receiver
                return complete
            finally:
                sender.cancel()
                receiver.cancel()

    async def _next(self, ws: ClientConnection) -> Message:
        while True:
            try:
                msg = decode(await asyncio.wait_for(ws.recv(), EVENT_TIMEOUT_S))
            except ProtocolError as exc:
                raise LinkError(f"the engine sent an invalid message: {redact(str(exc))}") from exc
            if msg is not None:  # unknown types are skipped
                return msg

    @staticmethod
    def _describe(error: Error | None) -> str:
        return f"{error.message} ({error.code})" if error else "no reason given"

    async def _send_audio(self, ws: ClientConnection, expected_ms: int) -> bool:
        while True:
            if self.sent < len(self.buffer):
                frame = self.buffer[self.sent]
                if frame.position_ms != expected_ms:
                    return False
                self.sent += 1  # before the await: a frame evicted meanwhile counts as sent
                await ws.send(frame.pcm)
                expected_ms = frame.end_ms
            elif self.ended:
                return True
            else:
                self.has_input.clear()
                await self.has_input.wait()

    def _session_id(self, seg: int) -> int:
        if seg not in self.seg_ids:
            self.seg_ids[seg] = self.next_id()
        return self.seg_ids[seg]

    async def _receive(self, ws: ClientConnection) -> None:
        """Forward events until `closed`; raises LinkError when the stream fails."""
        error: Error | None = None
        while True:
            msg = await self._next(ws)
            if isinstance(msg, Partial | Final | TranslationDelta | Translation):
                msg = dataclasses.replace(msg, seg=self._session_id(msg.seg))
            if isinstance(msg, Final) and self.translate:
                self.untranslated.append(msg.seg)
            elif isinstance(msg, Translation) and msg.seg in self.untranslated:
                self.untranslated.remove(msg.seg)
            if isinstance(msg, Final | Stats):
                self._commit(msg.committed_ms)
            if isinstance(msg, Closed):
                if msg.reason == "error":
                    raise LinkError(f"the engine ended the stream: {self._describe(error)}")
                return
            if isinstance(msg, Error) and msg.fatal:
                error = msg
            self._emit(msg)
