"""Engine endpoints: health checks and the managed local engine process."""

from __future__ import annotations

import asyncio
import json
import socket
import sys
import time
import urllib.request
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from live_interpreter.config import Config, Endpoint, secret
from live_interpreter.protocol import HEALTH_PATH

STARTUP_TIMEOUT_S = 300  # a cold model load can take minutes
STOP_TIMEOUT_S = 10

# Health checks go straight to the engine, never through a proxy from the environment.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class EndpointError(Exception):
    """No engine could be reached or started; the message says why."""


def _health(url: str, timeout: float) -> dict[str, Any] | None:
    http = "http" + url.removeprefix("ws").rstrip("/") + HEALTH_PATH
    try:
        with _opener.open(http, timeout=timeout) as response:
            return json.loads(response.read())
    except (OSError, ValueError):
        return None


async def health(url: str, timeout: float = 3) -> dict[str, Any] | None:
    """The engine's health, or None when it does not answer in time."""
    return await asyncio.to_thread(_health, url, timeout)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ManagedEngine:
    """The local engine as a child process of the client.

    It runs in its own process group, so an interrupt in the terminal reaches only the client,
    which then stops the session in order. It exits when its standard input closes, which also
    happens when the client is killed.
    """

    def __init__(self, profile: str, config_path: Path | None, log_path: Path) -> None:
        self.profile = profile
        self.config_path = config_path
        self.log_path = log_path
        self.proc: asyncio.subprocess.Process | None = None

    async def start(self) -> str:
        port = _free_port()
        url = f"ws://127.0.0.1:{port}"
        config = ["--config", str(self.config_path)] if self.config_path else []
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("wb") as log:
            self.proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-m",
                "live_interpreter",
                *config,
                "engine",
                "--profile",
                self.profile,
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--managed",
                stdin=asyncio.subprocess.PIPE,
                stdout=log,
                stderr=log,
                start_new_session=True,
            )
        deadline = time.monotonic() + STARTUP_TIMEOUT_S
        while time.monotonic() < deadline:
            if self.proc.returncode is not None:
                raise EndpointError(
                    f"the local engine exited with code {self.proc.returncode}; see {self.log_path}"
                )
            state = await health(url, timeout=1)
            if state and state.get("state") == "ready":
                return url
            await asyncio.sleep(0.1)
        await self.stop()
        raise EndpointError(f"the local engine was not ready after {STARTUP_TIMEOUT_S} s")

    async def stop(self) -> None:
        proc = self.proc
        if proc is None or proc.returncode is not None:
            return
        assert proc.stdin is not None
        proc.stdin.close()  # the engine's signal to stop
        try:
            await asyncio.wait_for(proc.wait(), STOP_TIMEOUT_S)
        except TimeoutError:
            proc.kill()
            await proc.wait()


@dataclass(frozen=True)
class Connection:
    endpoint: Endpoint
    url: str
    token: str | None


@asynccontextmanager
async def open_endpoint(config: Config, config_path: Path | None) -> AsyncGenerator[Connection]:
    """Connection details for the first configured endpoint, starting the local engine
    for a managed endpoint and stopping it afterwards."""
    # shortcut: the first endpoint only; probing in order and failover come with tasks 10.3-10.4.
    endpoint = config.endpoints[0]
    if endpoint.url:
        if await health(endpoint.url) is None:
            raise EndpointError(f"engine {endpoint.name} at {endpoint.url} does not answer")
        yield Connection(endpoint, endpoint.url, secret(endpoint.token_env))
        return
    assert endpoint.profile is not None
    engine = ManagedEngine(endpoint.profile, config_path, config.data_dir / "logs" / "engine.log")
    try:
        url = await engine.start()
        yield Connection(endpoint, url, secret(config.engine.token_env))
    finally:
        await engine.stop()
