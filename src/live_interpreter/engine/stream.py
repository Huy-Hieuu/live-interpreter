"""One stream: negotiation, then the pipeline for its audio. Owns all of the stream's state."""

from __future__ import annotations

from typing import NoReturn

from websockets.asyncio.server import ServerConnection

from live_interpreter.protocol import (
    AUDIO_ENCODING,
    CHANNELS,
    PROTOCOL_VERSION,
    SAMPLE_RATE,
    Closed,
    Error,
    Message,
    ProtocolError,
    Ready,
    Start,
    Stop,
    decode,
    encode,
)

from .log import log
from .models import ModelHost

LANGUAGE_PAIRS = {("en", "vi")}


class StreamClosed(Exception):
    """The stream has ended; nothing more is sent."""


class Stream:
    def __init__(self, conn: ServerConnection, host: ModelHost, stream_id: str) -> None:
        self.conn = conn
        self.host = host
        self.id = stream_id

    async def send(self, msg: Message) -> None:
        await self.conn.send(encode(msg))

    async def fail(self, code: str, message: str) -> NoReturn:
        """Fatal error: report it, close the stream and end it."""
        log("stream_error", stream=self.id, code=code, fatal=True)
        await self.send(Error(code=code, message=message, fatal=True))
        await self.send(Closed(reason="error"))
        raise StreamClosed

    async def negotiate(self) -> Start:
        while True:
            frame = await self.conn.recv()
            if isinstance(frame, bytes):
                await self.fail("protocol_violation", "Audio was sent before the ready message.")
            try:
                msg = decode(frame)
            except ProtocolError as exc:
                await self.fail("protocol_violation", f"Invalid start message: {exc}")
            if msg is not None:  # unknown message types are skipped
                break
        if not isinstance(msg, Start):
            await self.fail("protocol_violation", f"Expected start, got {msg.TYPE}.")
        if msg.protocol != PROTOCOL_VERSION:
            await self.fail(
                "unsupported_protocol",
                f"Protocol {msg.protocol} is not supported; this engine speaks {PROTOCOL_VERSION}.",
            )
        audio = msg.audio
        if (audio.encoding, audio.sample_rate, audio.channels) != (
            AUDIO_ENCODING,
            SAMPLE_RATE,
            CHANNELS,
        ):
            await self.fail(
                "unsupported_audio",
                f"Audio must be {AUDIO_ENCODING}, {SAMPLE_RATE} Hz, {CHANNELS} channel.",
            )
        if (msg.source_lang, msg.target_lang) not in LANGUAGE_PAIRS:
            pairs = ", ".join(f"{s} -> {t}" for s, t in sorted(LANGUAGE_PAIRS))
            await self.fail(
                "unsupported_language",
                f"{msg.source_lang} -> {msg.target_lang} is not offered; available: {pairs}.",
            )
        return msg

    async def run(self) -> None:
        try:
            await self.negotiate()
            await self.send(Ready(stream=self.id, engine=self.host.info()))
            log("stream_open", stream=self.id)
            async for frame in self.conn:
                if isinstance(frame, bytes):
                    continue
                try:
                    msg = decode(frame)
                except ProtocolError as exc:
                    await self.send(Error(code="invalid_message", message=str(exc), fatal=False))
                    continue
                if isinstance(msg, Stop):
                    await self.send(Closed(reason="stopped"))
                    return
                if isinstance(msg, Start):
                    await self.send(
                        Error(code="unexpected_message", message="Already started.", fatal=False)
                    )
        except StreamClosed:
            return
