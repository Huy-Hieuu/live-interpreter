"""Shared test helpers: synthetic audio, engine processes and a minimal stream client.

All audio is generated; no recording is ever used.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import wave
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from websockets.asyncio.client import ClientConnection, connect

from live_interpreter.protocol import (
    AudioFormat,
    Closed,
    Message,
    Ready,
    Start,
    Stats,
    Stop,
    decode,
    encode,
)

RATE = 16000
EXTERNAL_ENGINE_URL = os.environ.get("LI_ENGINE_URL")
CONTRACT_SAMPLES = os.environ.get("LI_CONTRACT_SAMPLES")
# Real models process slower than tests send; wait for the backlog so stop measures only stop.
DRAIN = CONTRACT_SAMPLES is not None
own_engine_only = pytest.mark.skipif(
    EXTERNAL_ENGINE_URL is not None, reason="needs an engine started by the test"
)


def tone(seconds: float, amplitude: float = 0.5, freq: float = 440.0) -> bytes:
    """A sine tone as 16 kHz mono 16-bit PCM; the fake recogniser hears it as speech."""
    t = np.arange(round(seconds * RATE)) / RATE
    return (np.sin(2 * np.pi * freq * t) * amplitude * 32767).astype("<i2").tobytes()


def silence(seconds: float) -> bytes:
    return bytes(2 * round(seconds * RATE))


def speech(index: int = 0) -> bytes:
    """One sentence without surrounding silence: a tone for fake models, else public speech."""
    if CONTRACT_SAMPLES is None:
        return tone(3.2, amplitude=(0.5, 0.9)[index % 2])
    import soundfile as sf

    from live_interpreter.eval.datasets import load_samples

    samples = sorted(load_samples(Path(CONTRACT_SAMPLES)), key=lambda s: s.audio.stat().st_size)
    audio, rate = sf.read(samples[index % len(samples)].audio, dtype="float32")
    assert rate == RATE and audio.ndim == 1
    audio *= 0.5 / np.abs(audio).max()  # FLEURS clips peak near -50 dBFS
    voiced = np.flatnonzero(np.abs(audio) > 0.05)
    return (audio[voiced[0] : voiced[-1] + 1] * 32767).astype("<i2").tobytes()


def duration_ms(pcm: bytes) -> int:
    return len(pcm) * 1000 // (2 * RATE)


def sentences(count: int, pause_s: float = 0.8) -> tuple[bytes, list[tuple[int, int]]]:
    """Different sentences, each followed by a pause, and their known speech times."""
    pcm = b""
    times = []
    for index in range(count):
        sentence = speech(index)
        start = duration_ms(pcm)
        times.append((start, start + duration_ms(sentence)))
        pcm += sentence + silence(pause_s)
    return pcm, times


def write_wav(path: Path, pcm: bytes) -> Path:
    """Write 16 kHz mono PCM as a WAV file (standard library only)."""
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(pcm)
    return path


def chunks(pcm: bytes, chunk_ms: int) -> Iterator[bytes]:
    size = chunk_ms * RATE // 1000 * 2
    for i in range(0, len(pcm), size):
        yield pcm[i : i + size]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def get_health(url: str) -> dict[str, Any] | None:
    """Health of the engine at a ws:// URL; None when it does not answer."""
    http = url.replace("ws://", "http://", 1).rstrip("/") + "/health"
    try:
        with urllib.request.urlopen(http, timeout=1) as response:
            return json.loads(response.read())
    except (urllib.error.URLError, OSError):
        return None


@dataclass
class EngineProcess:
    proc: subprocess.Popen[bytes]
    url: str
    log_path: Path

    def log(self) -> str:
        return self.log_path.read_text()

    def wait_ready(self, timeout: float = 20) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            health = get_health(self.url)
            if health and health["state"] == "ready":
                return health
            if self.proc.poll() is not None:
                raise RuntimeError(f"engine exited with {self.proc.returncode}:\n{self.log()}")
            time.sleep(0.05)
        raise TimeoutError(f"engine not ready after {timeout} s:\n{self.log()}")


def write_config(tmp_path: Path, text: str = "") -> Path:
    path = tmp_path / "config.toml"
    path.write_text(
        f'[client]\ndata_dir = "{tmp_path / "data"}"\n'
        f'[endpoints.local]\nmanaged = true\nprofile = "fake"\n{text}'
    )
    return path


@contextmanager
def running_engine(
    tmp_path: Path,
    profile: str = "fake",
    config: str = "",
    token: str | None = None,
    wait: bool = True,
) -> Generator[EngineProcess]:
    """Start `li engine` in a child process and stop it afterwards."""
    port = free_port()
    env = {k: v for k, v in os.environ.items() if k != "LI_ENGINE_TOKEN"}
    if token:
        env["LI_ENGINE_TOKEN"] = token
    log_path = tmp_path / f"engine-{port}.log"
    config_path = write_config(tmp_path, config)
    with log_path.open("wb") as log_file:
        proc = subprocess.Popen(
            [sys.executable, "-m", "live_interpreter", "--config", str(config_path)]
            + ["engine", "--profile", profile, "--port", str(port)],
            stderr=log_file,
            stdout=log_file,
            env=env,
        )
    engine = EngineProcess(proc, f"ws://127.0.0.1:{port}", log_path)
    try:
        if wait:
            engine.wait_ready()
        yield engine
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def start_message(**fields: Any) -> str:
    defaults: dict[str, Any] = {
        "protocol": 1,
        "audio": AudioFormat(encoding="pcm_s16le", sample_rate=16000, channels=1),
        "source_lang": "en",
        "target_lang": "vi",
    }
    return encode(Start(**{**defaults, **fields}))


def open_stream(url: str, token: str | None = None) -> connect:
    headers = {"Authorization": f"Bearer {token}"} if token else None
    return connect(
        url.rstrip("/") + "/stream", additional_headers=headers, proxy=None, compression=None
    )


@dataclass
class StreamResult:
    events: list[Message]
    times: list[float]  # arrival time of each event, time.monotonic()
    sent_at: float  # after the last audio chunk
    stop_at: float

    def of[T](self, kind: type[T]) -> list[T]:
        return [e for e in self.events if isinstance(e, kind)]


async def run_stream(
    url: str,
    pcm: bytes,
    token: str | None = None,
    chunk_ms: int = 100,
    realtime: bool = False,
    timeout: float = 60,
    **start: Any,
) -> StreamResult:
    """Start a stream, send the audio (as fast as possible unless realtime), stop, read all."""
    events: list[Message] = []
    times: list[float] = []
    drained = asyncio.Event()
    end_ms = start.get("offset_ms", 0) + duration_ms(pcm)
    async with open_stream(url, token) as ws:
        await ws.send(start_message(**start))
        ready = decode(await ws.recv())
        assert isinstance(ready, Ready), ready

        async def read() -> None:
            async for frame in ws:
                msg = decode(frame)
                if msg is not None:
                    events.append(msg)
                    times.append(time.monotonic())
                    if isinstance(msg, Stats) and msg.received_ms == end_ms and not msg.lag_ms:
                        drained.set()
                    if isinstance(msg, Closed):
                        return

        reader = asyncio.create_task(read())
        async with asyncio.timeout(timeout):
            began = time.monotonic()
            for i, chunk in enumerate(chunks(pcm, chunk_ms)):
                if realtime:
                    await asyncio.sleep(max(0.0, began + i * chunk_ms / 1000 - time.monotonic()))
                await ws.send(chunk)
            sent_at = time.monotonic()
            if DRAIN:
                await drained.wait()
            stop_at = time.monotonic()
            await ws.send(encode(Stop()))
            await reader
    return StreamResult(events, times, sent_at, stop_at)


async def read_until_closed(ws: ClientConnection, timeout: float = 30) -> list[Message]:
    """All messages up to and including `closed`; unknown types are skipped."""
    events: list[Message] = []
    async with asyncio.timeout(timeout):
        async for frame in ws:
            msg = decode(frame)
            if msg is not None:
                events.append(msg)
                if isinstance(msg, Closed):
                    break
    return events
