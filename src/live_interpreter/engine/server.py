"""The engine server: WebSocket stream endpoint and health check on one port. No model code."""

from __future__ import annotations

import asyncio
import hmac
import ipaddress
import itertools
import sys
import threading

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request, Response

from live_interpreter.config import Config, redact, secret
from live_interpreter.protocol import HEALTH_PATH, STREAM_PATH, Health, encode_health

from .log import log, log_text_on
from .models import EngineError, ModelHost
from .stream import Stream


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False  # a host name: treat as reachable from the network


class Engine:
    def __init__(self, host: ModelHost, token: str | None) -> None:
        self.host = host
        self.token = token
        self.state = "loading"
        self.streams = 0
        self._ids = itertools.count(1)

    def health(self) -> Health:
        return Health(state=self.state, engine=self.host.info(), streams=self.streams)

    def process_request(self, conn: ServerConnection, request: Request) -> Response | None:
        if request.path == HEALTH_PATH:
            response = conn.respond(200, encode_health(self.health()) + "\n")
            response.headers["Content-Type"] = "application/json"
            return response
        if request.path != STREAM_PATH:
            return conn.respond(404, "Not found.\n")
        if self.token is not None:
            given = request.headers.get("Authorization", "")
            if not hmac.compare_digest(given.encode(), f"Bearer {self.token}".encode()):
                log("stream_refused", reason="token")
                return conn.respond(401, "Missing or wrong token.\n")
        if self.state != "ready":
            return conn.respond(503, "The engine is loading its models.\n")
        return None

    async def handle(self, conn: ServerConnection) -> None:
        self.streams += 1
        try:
            await Stream(conn, self.host, f"s{next(self._ids)}").run()
        except ConnectionClosed:
            pass  # the client went away; the stream's state is dropped with it
        finally:
            self.streams -= 1


def _watch_stdin(loop: asyncio.AbstractEventLoop, done: asyncio.Event) -> None:
    """A managed engine stops when its parent's end of standard input closes."""
    sys.stdin.read()
    loop.call_soon_threadsafe(done.set)


async def _serve(engine: Engine, host: str, port: int, managed: bool) -> int:
    done = asyncio.Event()
    if managed:
        loop = asyncio.get_running_loop()
        threading.Thread(target=_watch_stdin, args=(loop, done), daemon=True).start()
    async with serve(
        engine.handle,
        host,
        port,
        process_request=engine.process_request,
        compression=None,  # PCM does not compress; JSON events are small
    ) as server:
        bound = server.sockets[0].getsockname()[1]
        log("listening", host=host, port=bound, profile=engine.host.profile.name)
        try:
            await engine.host.load()
        except Exception as exc:
            log("load_failed", error=type(exc).__name__)
            print(f"li engine: could not load models: {redact(str(exc))}", file=sys.stderr)
            return 1
        engine.state = "ready"
        log("ready")
        await done.wait()
    return 0


def run_engine(config: Config, profile_name: str, host: str, port: int, managed: bool) -> int:
    profile = config.profiles.get(profile_name)
    if profile is None:
        known = ", ".join(config.profiles)
        print(f"li engine: unknown profile {profile_name!r} (known: {known})", file=sys.stderr)
        return 2
    token = secret(config.engine.token_env)
    if not is_loopback(host) and token is None:
        variable = config.engine.token_env or "named by engine.token_env"
        print(
            f"li engine: refusing to listen on {host} without a token: "
            f"set the environment variable {variable}",
            file=sys.stderr,
        )
        return 2
    if config.log_text:
        log_text_on()
    try:
        model_host = ModelHost(profile)
    except EngineError as exc:
        print(f"li engine: {redact(str(exc))}", file=sys.stderr)
        return 2
    try:
        return asyncio.run(_serve(Engine(model_host, token), host, port, managed))
    except KeyboardInterrupt:
        return 0
