"""Replays a joined evaluation stream to an engine and records events with arrival times."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from websockets.asyncio.client import connect

from live_interpreter.protocol import (
    AUDIO_ENCODING,
    CHANNELS,
    PROTOCOL_VERSION,
    SAMPLE_RATE,
    STREAM_PATH,
    Activity,
    AudioFormat,
    Closed,
    EngineInfo,
    Error,
    Final,
    Partial,
    Ready,
    Start,
    Stats,
    Stop,
    Translation,
    decode,
    encode,
)

from .metrics import Received, Sent, Utterance

CHUNK_MS = 100
LEAD_S = 1.0
PAUSE_S = 1.0  # longer than the 600 ms pause that closes a segment
NONSPEECH_S = 10.0
SPEECH_PEAK = 0.5
VOICED = 0.05  # of the peak; the first and last louder samples bound the known speech


class ReplayError(Exception):
    """The engine refused or ended the evaluation stream."""


@dataclass(frozen=True)
class Layout:
    pcm: bytes
    utterances: list[Utterance]
    nonspeech: list[tuple[int, int, str]]  # start_ms, end_ms, kind


@dataclass(frozen=True)
class Replay:
    engine: EngineInfo
    received: list[Received]
    sent: list[Sent] | None  # None unless the pace was real time


def music(seconds: float, seed: int = 7) -> np.ndarray:
    """Instrumental-like audio: plucked chords with harmonics and no voice."""
    rng = np.random.default_rng(seed)
    note = int(0.5 * SAMPLE_RATE)
    t = np.arange(note) / SAMPLE_RATE
    envelope = np.exp(-4 * t)
    notes = []
    for _ in range(int(seconds * 2)):
        roots = 220 * 2 ** (rng.integers(0, 12, size=3) / 12)
        chord = sum(
            np.sin(2 * np.pi * root * harmonic * t) / harmonic
            for root in roots
            for harmonic in (1, 2, 3)
        )
        notes.append(chord * envelope)
    audio = np.concatenate(notes)
    return (0.3 * audio / np.abs(audio).max()).astype(np.float32)


def layout(clips: Sequence[tuple[np.ndarray, str, str]]) -> Layout:
    """Join clips with pauses, a music stretch after the first third and a silent stretch after
    the second third; known positions come from the voiced part of each clip."""
    parts = [np.zeros(int(LEAD_S * SAMPLE_RATE), dtype=np.float32)]
    position = len(parts[0])
    utterances = []
    nonspeech = []

    def add(audio: np.ndarray) -> None:
        nonlocal position
        parts.append(audio)
        position += len(audio)

    def ms(samples: int) -> int:
        return int(samples) * 1000 // SAMPLE_RATE

    for index, (clip, text, vietnamese) in enumerate(clips):
        audio = clip * (SPEECH_PEAK / np.abs(clip).max())
        voiced = np.flatnonzero(np.abs(audio) > VOICED * SPEECH_PEAK)
        start, end = ms(position + voiced[0]), ms(position + voiced[-1] + 1)
        utterances.append(Utterance(start, end, text, vietnamese))
        add(audio.astype(np.float32))
        add(np.zeros(int(PAUSE_S * SAMPLE_RATE), dtype=np.float32))
        for kind, at in (("music", len(clips) // 3), ("silence", 2 * len(clips) // 3)):
            if index + 1 == at:
                stretch = (
                    music(NONSPEECH_S)
                    if kind == "music"
                    else np.zeros(int(NONSPEECH_S * SAMPLE_RATE), dtype=np.float32)
                )
                nonspeech.append((ms(position), ms(position + len(stretch)), kind))
                add(stretch)
                add(np.zeros(int(PAUSE_S * SAMPLE_RATE), dtype=np.float32))
    pcm = (np.concatenate(parts) * 32767).astype("<i2").tobytes()
    return Layout(pcm, utterances, nonspeech)


async def replay(url: str, token: str | None, pcm: bytes, realtime: bool) -> Replay:
    """Send the stream (at real time or as fast as possible), wait until the engine has
    processed it, stop, and collect every event; translations only when the engine has a
    translation model."""
    headers = {"Authorization": f"Bearer {token}"} if token else None
    chunk = CHUNK_MS * SAMPLE_RATE // 1000 * 2
    end_ms = len(pcm) * 1000 // (2 * SAMPLE_RATE)
    received: list[Received] = []
    sent: list[Sent] = []
    drained = asyncio.Event()
    async with connect(
        url.rstrip("/") + STREAM_PATH, additional_headers=headers, proxy=None, compression=None
    ) as ws:
        start = Start(
            protocol=PROTOCOL_VERSION,
            audio=AudioFormat(encoding=AUDIO_ENCODING, sample_rate=SAMPLE_RATE, channels=CHANNELS),
            source_lang="en",
            target_lang="vi",
            translate=True,
        )
        await ws.send(encode(start))
        ready = decode(await ws.recv())
        if not isinstance(ready, Ready):
            raise ReplayError(f"the engine refused the stream: {ready}")

        async def read() -> None:
            async for frame in ws:
                msg = decode(frame)
                if isinstance(msg, Partial | Final | Activity) or (
                    isinstance(msg, Translation) and ready.engine.mt
                ):
                    received.append(Received(msg, time.monotonic()))
                elif isinstance(msg, Stats) and msg.received_ms == end_ms and not msg.lag_ms:
                    drained.set()
                elif isinstance(msg, Error) and msg.fatal:
                    raise ReplayError(f"the engine ended the stream: {msg.code}: {msg.message}")
                elif isinstance(msg, Closed):
                    return
            raise ReplayError("the engine closed the connection")

        reader = asyncio.create_task(read())
        try:
            began = time.monotonic()
            for offset in range(0, len(pcm), chunk):
                data = pcm[offset : offset + chunk]
                position_ms = (offset + len(data)) * 1000 // (2 * SAMPLE_RATE)
                if realtime:  # a chunk leaves once its audio has fully played
                    await asyncio.sleep(max(0.0, began + position_ms / 1000 - time.monotonic()))
                await ws.send(data)
                sent.append(Sent(position_ms, time.monotonic()))
            waiter = asyncio.create_task(drained.wait())
            await asyncio.wait({waiter, reader}, return_when=asyncio.FIRST_COMPLETED)
            waiter.cancel()
            if reader.done():
                reader.result()
            await ws.send(encode(Stop()))
            await reader
        finally:
            reader.cancel()
    return Replay(ready.engine, received, sent if realtime else None)
