"""Shared test helpers: synthetic audio, engine processes and a minimal stream client.

All audio is generated; no recording is ever used.
"""

from __future__ import annotations

import asyncio
import json
import os
import selectors
import socket
import subprocess
import sys
import textwrap
import threading
import time
import urllib.error
import urllib.request
import wave
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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


class VirtualLoop(asyncio.SelectorEventLoop):
    """An event loop whose clock moves only when everything waits: a sleep takes no real time
    and ends at an exact time. Only for code without threads, sockets or processes."""

    def __init__(self) -> None:
        self.now = 0.0
        loop = self

        class Selector(selectors.DefaultSelector):
            def select(
                self, timeout: float | None = None
            ) -> list[tuple[selectors.SelectorKey, int]]:
                assert timeout is not None, "nothing left to wait for"
                loop.now += max(0.0, timeout)
                return super().select(0)

        super().__init__(Selector())

    def time(self) -> float:
        return self.now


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


@dataclass
class LLMStub:
    """An OpenAI-compatible chat server for tests.

    `mode` is `ok` (answers `vi <text>`), `stall` (answers only after `release`), `error`
    (HTTP 500), `empty` (an empty answer) or `cut` (the answer breaks off after two words);
    `requests` records each request body.
    """

    mode: str = "ok"
    port: int = 0
    models: list[str] = field(default_factory=lambda: ["stub"])
    requests: list[dict[str, Any]] = field(default_factory=list)
    headers: list[dict[str, str]] = field(default_factory=list)
    release: threading.Event = field(default_factory=threading.Event)
    server: ThreadingHTTPServer | None = None

    @property
    def url(self) -> str:
        assert self.server is not None
        return f"http://127.0.0.1:{self.server.server_address[1]}/v1"

    def __enter__(self) -> LLMStub:
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                pass

            def _json(self, status: int, body: object) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                if stub.mode == "error":
                    self._json(500, {"error": "down"})
                else:
                    self._json(200, {"data": [{"id": model} for model in stub.models]})

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/api/pull":  # Ollama's model download, streamed progress
                    stub.models.append(body["model"])
                    self.send_response(200)
                    self.end_headers()
                    for status in ("pulling manifest", "pulling 1234", "pulling 1234", "success"):
                        self.wfile.write(json.dumps({"status": status}).encode() + b"\n")
                    return
                stub.requests.append(body)
                stub.headers.append(dict(self.headers))
                if stub.mode == "stall":
                    stub.release.wait(30)
                if stub.mode == "error":
                    return self._json(500, {"error": "down"})
                text = "" if stub.mode == "empty" else f"vi {body['messages'][-1]['content']}"
                self.send_response(200)
                self.end_headers()
                for word in text.split(" ")[: 2 if stub.mode == "cut" else None]:
                    piece = {"choices": [{"delta": {"content": f"{word} "}}]}
                    self.wfile.write(f"data: {json.dumps(piece)}\n\n".encode())
                if stub.mode != "cut":
                    end = {"choices": [{"delta": {}, "finish_reason": "stop"}]}
                    self.wfile.write(f"data: {json.dumps(end)}\n\n".encode())
                    self.wfile.write(b"data: [DONE]\n\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc: object) -> None:
        assert self.server is not None
        self.release.set()
        self.server.shutdown()
        self.server.server_close()


def write_config(tmp_path: Path, text: str = "", client: str = "") -> Path:
    """A config with the data under tmp_path and a managed fake engine named local;
    `client` adds keys to the client table, `text` adds tables."""
    path = tmp_path / "config.toml"
    path.write_text(
        f'[client]\ndata_dir = "{tmp_path / "data"}"\n{client}'
        f'[endpoints.local]\nmanaged = true\nprofile = "fake"\n{text}'
    )
    return path


# A copilot model in the dialect of `kind = "command"`; the argument is what it does:
# `ok` answers, `leak` also opens a connection, `crash` ends, anything else never answers. Only
# `ok` can write a recap; the others end.
COPILOT_MODEL = """
import json, socket, sys
mode = sys.argv[1]
def send(**frame):
    print(json.dumps(frame), flush=True)
for line in sys.stdin:
    message = json.loads(line)
    if message["type"] != "prompt":
        send(type="response", id=message["id"], success=True)
    elif mode == "crash" or (mode != "ok" and message["message"].startswith("Transcript:")):
        sys.exit(3)
    elif mode in ("ok", "leak"):
        if mode == "leak":  # an address for documentation; connecting UDP sends nothing
            out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            out.connect(("192.0.2.1", 9))
        if message["message"].startswith("Transcript:"):
            answer = ("ME [1] Do that.\\n",)
        else:
            answer = ("question\\n", "EN: I can do that.\\n", "VI: Được.\\n")
        for text in answer:
            send(type="message_update", assistantMessageEvent={"type": "text_delta", "delta": text})
        send(type="prompt_result", id=message["id"])
"""


def copilot_config(tmp_path: Path, mode: str, recipient: str = "local", text: str = "") -> Path:
    """`write_config` with the model above for the copilot; `text` adds keys to its table."""
    script = tmp_path / "model.py"
    script.write_text(COPILOT_MODEL)
    command = json.dumps([sys.executable, str(script), mode, "{system_file}"])
    return write_config(
        tmp_path,
        f'[copilot]\nmodel = "stub"\n{text}[models.stub]\nkind = "command"\n'
        f'command = {command}\nrecipient = "{recipient}"\n',
    )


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


APPS = (
    "com.google.Chrome\\tGoogle Chrome\\n"
    "us.zoom.xos\\tzoom.us\\n"
    "com.google.Chrome.beta\\tGoogle Chrome Beta\\n"
)


def fake_helper(
    tmp_path: Path, body: str = "", system: str = "granted", mic: str = "granted"
) -> Path:
    """A capture helper: `body` runs for a capture; `run` counts the starts from 0."""
    script = tmp_path / "audiotap"
    state = tmp_path / "runs"
    script.write_text(
        f"#!{sys.executable}\n"
        + textwrap.dedent(
            f"""\
            import pathlib, sys, time
            state = pathlib.Path({str(state)!r})
            run = int(state.read_text()) if state.exists() else 0
            args = sys.argv[1:]
            if args == ["--list-apps"]:
                sys.stdout.write("{APPS}")
                sys.exit(0)
            if args == ["--check"]:
                print("system-audio {system}")
                print("microphone {mic}")
                sys.exit(0)
            state.write_text(str(run + 1))
            pathlib.Path({str(tmp_path / "args")!r}).write_text(" ".join(args))

            def play(seconds, sample=b"\\x10\\x00"):
                for _ in range(round(seconds * 10)):
                    sys.stdout.buffer.write(sample * 1600)
                    sys.stdout.buffer.flush()
                    time.sleep(0.1)

            """
        )
        + textwrap.dedent(body)
    )
    script.chmod(0o755)
    return script
