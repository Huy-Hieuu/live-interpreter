"""Engine endpoints: health checks, the managed local engine process, and the pool that
chooses the engine of a session and moves to another one when it fails."""

from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import sys
import time
import urllib.request
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from live_interpreter.config import Config, secret
from live_interpreter.protocol import HEALTH_PATH

from .status import Status

STARTUP_TIMEOUT_S = 300  # a cold model load can take minutes
STOP_TIMEOUT_S = 10
PROBE_TIMEOUT_S = 3  # an endpoint that is not ready within this is skipped
MAX_RESTARTS = 3  # of a managed engine in one session
RETRY_DELAYS_S = (1, 2, 5, 10)  # between rounds while no endpoint is ready; then every 10 s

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

    def __init__(
        self, profile: str, config_path: Path | None, log_path: Path, append: bool = False
    ) -> None:
        self.profile = profile
        self.config_path = config_path
        self.log_path = log_path
        self.append = append  # a restart keeps the log of the engine it replaces
        self.proc: asyncio.subprocess.Process | None = None
        self.url: str | None = None

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    async def start(self) -> str:
        port = _free_port()
        url = f"ws://127.0.0.1:{port}"
        config = ["--config", str(self.config_path)] if self.config_path else []
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("ab" if self.append else "wb") as log:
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
                self.url = url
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
            await self.kill()

    async def kill(self) -> None:
        if self.proc is not None and self.proc.returncode is None:
            self.proc.kill()
            await self.proc.wait()


@dataclass(frozen=True, eq=False)  # each connection is distinct, even to the same engine
class Connection:
    endpoint: str  # its name in the configuration
    url: str
    token: str | None


class NoEngine(Exception):
    """The session is stopping while no engine is available."""


class Engines(Protocol):
    """Where a link opens its streams."""

    async def current(self) -> Connection:
        """The engine in use; waits while there is none. Raises NoEngine when the session
        stops meanwhile, and EndpointError when no endpoint can be tried any more."""
        ...

    async def failed(self, connection: Connection, reason: str) -> None:
        """A stream on `connection` failed; returns once another engine is in use or the
        session stops."""
        ...


class EnginePool:
    """The configured endpoints of one session, in order of preference.

    It starts on the first endpoint that is ready, starting the local engine itself for a
    managed endpoint. When the engine in use fails, every link of the session moves to the
    next endpoint (wrapping round, the failed one last) and stays there. While no endpoint
    is ready it keeps trying; the links keep their audio meanwhile.
    """

    def __init__(
        self,
        config: Config,
        config_path: Path | None,
        on_state: Callable[[Status], None] = lambda status: None,
        probe: Callable[[str, float], Awaitable[dict[str, Any] | None]] = health,
        retry_delays_s: Sequence[float] = RETRY_DELAYS_S,
    ) -> None:
        self.endpoints = config.endpoints
        self.config_path = config_path
        self.engine_token = secret(config.engine.token_env)
        self.log_path = config.data_dir / "logs" / "engine.log"
        self.on_state = on_state
        self.probe = probe
        self.retry_delays_s = retry_delays_s
        self.managed: dict[str, ManagedEngine] = {}
        # shortcut: three restarts of a managed engine per session, not per crash-free
        # period; count per period if long sessions see more unrelated crashes.
        self.restarts: dict[str, int] = {}
        self._connection: Connection | None = None
        self._index = 0
        self._changed = asyncio.Event()  # an engine is in use, or there will be none
        self._stopping = asyncio.Event()
        self._fatal: EndpointError | None = None
        self._lock = asyncio.Lock()

    async def __aenter__(self) -> EnginePool:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def start(self) -> Connection:
        """Use the first endpoint that is ready; raises EndpointError when none is."""
        reasons = []
        for index in range(len(self.endpoints)):
            try:
                connection = await self._connect(index)
            except EndpointError as exc:
                reasons.append(str(exc))
                continue
            self._use(index, connection)
            return connection
        raise EndpointError("no engine is available: " + "; ".join(reasons))

    async def current(self) -> Connection:
        while (connection := self._connection) is None:
            if self._fatal:
                raise self._fatal
            if self._stopping.is_set():
                raise NoEngine
            self._changed.clear()
            await self._changed.wait()
        return connection

    async def failed(self, connection: Connection, reason: str) -> None:
        async with self._lock:
            if connection is not self._connection:
                return  # another link of the session reported it first
            self._connection = None
            self.on_state(Status("reconnecting", connection.endpoint, detail=reason))
            if engine := self.managed.get(connection.endpoint):
                await engine.kill()  # crashed or frozen; a new one is started if needed
            await self._recover()

    def stop(self) -> None:
        """The session is stopping: stop waiting for an engine."""
        self._stopping.set()
        self._changed.set()

    async def close(self) -> None:
        self.stop()
        for engine in self.managed.values():
            await engine.stop()

    def _use(self, index: int, connection: Connection) -> None:
        self._index, self._connection = index, connection
        self.on_state(Status("live", connection.endpoint, fallback=index != 0))
        self._changed.set()

    async def _recover(self) -> None:
        count = len(self.endpoints)
        order = [(self._index + step) % count for step in range(1, count + 1)]
        delays = iter(self.retry_delays_s)
        interrupted = False
        while not self._stopping.is_set():
            tried = False
            for index in order:
                endpoint = self.endpoints[index]
                if endpoint.url is None and self.restarts.get(endpoint.name, 0) >= MAX_RESTARTS:
                    continue
                tried = True
                try:
                    connection = await self._connect(index)
                except EndpointError:
                    continue
                self._use(index, connection)
                return
            if not tried:
                self._fatal = EndpointError(
                    f"the local engine failed {MAX_RESTARTS} times; see {self.log_path}"
                )
                self._changed.set()
                return
            if not interrupted:
                self.on_state(Status("interrupted"))
                interrupted = True
            delay = next(delays, self.retry_delays_s[-1])
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), delay)
        self._changed.set()

    async def _connect(self, index: int) -> Connection:
        endpoint = self.endpoints[index]
        if endpoint.url:
            state = await self.probe(endpoint.url, PROBE_TIMEOUT_S)
            if state is None:
                raise EndpointError(f"engine {endpoint.name} at {endpoint.url} does not answer")
            if state.get("state") != "ready":
                raise EndpointError(f"engine {endpoint.name} is {state.get('state')}, not ready")
            return Connection(endpoint.name, endpoint.url, secret(endpoint.token_env))
        assert endpoint.profile is not None
        engine = self.managed.get(endpoint.name)
        if engine is None or not engine.running:
            restart = engine is not None
            if restart:
                self.restarts[endpoint.name] = self.restarts.get(endpoint.name, 0) + 1
            engine = ManagedEngine(endpoint.profile, self.config_path, self.log_path, restart)
            self.managed[endpoint.name] = engine
            await engine.start()
        assert engine.url is not None
        return Connection(endpoint.name, engine.url, self.engine_token)
