"""EngineLink: one source's stream to one engine.

The link keeps every frame after the engine's committed position, up to 60 seconds, in its
replay buffer: it is the send queue, the holding area while no stream is open, and (later)
the replay source after a failover. Engine segment numbers restart with every stream; the
link maps them to session segment identifiers, which increase over the whole session.
"""

from __future__ import annotations

import asyncio
import dataclasses
from collections import deque
from collections.abc import AsyncIterator, Callable

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import WebSocketException

from live_interpreter.protocol import (
    AUDIO_ENCODING,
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
    decode,
    encode,
)

from .audio import Frame

REPLAY_MS = 60_000
OPEN_TIMEOUT_S = 10


class LinkError(Exception):
    """The stream failed; the message says why."""


class EngineLink:
    def __init__(
        self,
        url: str,
        token: str | None,
        next_id: Callable[[], int],
        translate: bool = True,
        fast: bool = False,
        replay_ms: int = REPLAY_MS,
    ) -> None:
        self.url = url.rstrip("/") + STREAM_PATH
        self.token = token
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
        self.queue: asyncio.Queue[Message | None] = asyncio.Queue()
        self.seg_ids: dict[int, int] = {}
        self.engine: EngineInfo | None = None
        self.offset_ms = 0  # session timeline position where the current stream starts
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

    async def events(self) -> AsyncIterator[Message]:
        """Engine events with session segment identifiers, and gaps of dropped audio."""
        while (msg := await self.queue.get()) is not None:
            yield msg

    def _emit(self, msg: Message) -> None:
        self.queue.put_nowait(msg)

    def _emit_dropped(self) -> None:
        if self.dropped:
            start, end = self.dropped
            self._emit(Gap(start_ms=start, end_ms=end, reason="replay_overflow"))
            self.dropped = None

    # Streaming -------------------------------------------------------------------------------

    async def run(self) -> None:
        """Stream until the input has ended and the engine has closed the last stream."""
        try:
            while True:
                while self.sent == len(self.buffer) and not self.ended:
                    self.has_input.clear()
                    await self.has_input.wait()
                self._emit_dropped()
                if self.sent == len(self.buffer):
                    return
                # A new stream starts at the first unsent frame. This happens at the start
                # and after unsent audio was dropped, which breaks the stream's timeline.
                if await self._stream(self.buffer[self.sent].position_ms):
                    return
        except (OSError, TimeoutError, WebSocketException) as exc:
            raise LinkError(f"connection to the engine failed: {exc}") from exc
        finally:
            self.queue.put_nowait(None)

    async def _stream(self, offset_ms: int) -> bool:
        """One stream; True when all input was sent, False when the timeline broke."""
        self.seg_ids = {}
        self.offset_ms = offset_ms
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else None
        async with connect(
            self.url,
            additional_headers=headers,
            proxy=None,  # audio goes to the configured engine and nowhere else
            compression=None,
            open_timeout=OPEN_TIMEOUT_S,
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
            self.engine = ready.engine
            self._emit(ready)
            sender = asyncio.create_task(self._send_audio(ws, offset_ms))
            receiver = asyncio.create_task(self._receive(ws))
            try:
                await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
                if receiver.done():
                    receiver.result()  # raises the reason
                    raise LinkError("the engine closed the stream")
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
                msg = decode(await ws.recv())
            except ProtocolError as exc:
                raise LinkError(f"the engine sent an invalid message: {exc}") from exc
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
            if isinstance(msg, Partial | Final | Translation):
                msg = dataclasses.replace(msg, seg=self._session_id(msg.seg))
            if isinstance(msg, Final | Stats):
                self._commit(msg.committed_ms)
            if isinstance(msg, Closed):
                if msg.reason == "error":
                    raise LinkError(f"the engine ended the stream: {self._describe(error)}")
                return
            if isinstance(msg, Error) and msg.fatal:
                error = msg
            self._emit(msg)
