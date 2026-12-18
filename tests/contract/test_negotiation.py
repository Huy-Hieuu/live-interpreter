"""Stream start, errors, health and access control."""

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from support import (
    get_health,
    open_stream,
    own_engine_only,
    read_until_closed,
    running_engine,
    start_message,
    tone,
    write_config,
)
from websockets.exceptions import InvalidStatus

from live_interpreter.protocol import Closed, Error, Ready, Stop, decode, encode


async def refused_with(url: str, token: str | None, first: str | bytes) -> str:
    """Send one frame and return the fatal error code, checking that `closed` follows."""
    async with open_stream(url, token) as ws:
        await ws.send(first)
        events = await read_until_closed(ws)
    error, closed = events
    assert isinstance(error, Error) and error.fatal
    assert isinstance(closed, Closed)
    assert error.message
    return error.code


def test_accepted_start(engine_url: str, engine_token: str | None) -> None:
    async def scenario() -> None:
        async with open_stream(engine_url, engine_token) as ws:
            await ws.send(start_message())
            ready = await ws.recv()
            await ws.send(encode(Stop()))
            rest = await read_until_closed(ws)
        msg = decode(ready)
        assert isinstance(msg, Ready)
        assert msg.stream
        assert msg.engine.version and msg.engine.profile and msg.engine.asr
        assert isinstance(rest[-1], Closed)

    asyncio.run(scenario())


def test_unsupported_protocol(engine_url: str, engine_token: str | None) -> None:
    code = asyncio.run(refused_with(engine_url, engine_token, start_message(protocol=2)))
    assert code == "unsupported_protocol"


def test_unsupported_language(engine_url: str, engine_token: str | None) -> None:
    first = start_message(source_lang="vi", target_lang="en")
    assert asyncio.run(refused_with(engine_url, engine_token, first)) == "unsupported_language"


def test_audio_before_ready(engine_url: str, engine_token: str | None) -> None:
    code = asyncio.run(refused_with(engine_url, engine_token, tone(0.1)))
    assert code == "protocol_violation"


def test_malformed_start(engine_url: str, engine_token: str | None) -> None:
    code = asyncio.run(refused_with(engine_url, engine_token, '{"type": "start"}'))
    assert code == "protocol_violation"


def test_non_fatal_error_keeps_the_stream_open(engine_url: str, engine_token: str | None) -> None:
    async def scenario() -> None:
        async with open_stream(engine_url, engine_token) as ws:
            await ws.send(start_message())
            await ws.recv()  # ready
            await ws.send(start_message())  # a second start is a non-fatal error
            await ws.send(tone(0.5))
            await ws.send(encode(Stop()))
            events = await read_until_closed(ws)
        errors = [e for e in events if isinstance(e, Error)]
        assert errors and not errors[0].fatal
        assert isinstance(events[-1], Closed) and events[-1].reason == "stopped"

    asyncio.run(scenario())


def test_health_ready(engine_url: str) -> None:
    health = get_health(engine_url)
    assert health is not None
    assert health["state"] == "ready"
    assert {"version", "profile", "asr", "mt_available"} <= health["engine"].keys()
    assert isinstance(health["streams"], int)


@own_engine_only
def test_health_loading_then_ready(tmp_path: Path) -> None:
    config = "[profiles.slow]\nasr = { adapter = 'fake', load_ms = 1500 }\n"
    with running_engine(tmp_path, profile="slow", config=config, wait=False) as engine:
        deadline = time.monotonic() + 10
        while (health := get_health(engine.url)) is None and time.monotonic() < deadline:
            time.sleep(0.02)
        assert health is not None and health["state"] == "loading"

        async def refused() -> int:
            with pytest.raises(InvalidStatus) as exc_info:
                async with open_stream(engine.url):
                    pass
            return exc_info.value.response.status_code

        assert asyncio.run(refused()) == 503
        assert engine.wait_ready()["engine"]["profile"] == "slow"


@own_engine_only
def test_missing_or_wrong_token_is_refused(tmp_path: Path) -> None:
    with running_engine(tmp_path, token="correct-token") as engine:

        async def status(token: str | None) -> int:
            try:
                async with open_stream(engine.url, token) as ws:
                    await ws.send(start_message())
                    assert isinstance(decode(await ws.recv()), Ready)
                    return 101
            except InvalidStatus as exc:
                return exc.response.status_code

        assert asyncio.run(status(None)) == 401
        assert asyncio.run(status("wrong-token")) == 401
        assert asyncio.run(status("correct-token")) == 101


@own_engine_only
def test_non_loopback_without_token_refuses_to_start(tmp_path: Path) -> None:
    env = {k: v for k, v in os.environ.items() if k != "LI_ENGINE_TOKEN"}
    result = subprocess.run(
        [sys.executable, "-m", "live_interpreter", "--config", str(write_config(tmp_path))]
        + ["engine", "--profile", "fake", "--host", "0.0.0.0", "--port", "0"],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert result.returncode == 2
    assert "without a token" in result.stderr and "LI_ENGINE_TOKEN" in result.stderr


@own_engine_only
def test_default_listen_address_is_loopback(tmp_path: Path) -> None:
    with running_engine(tmp_path) as engine:
        assert '"host": "127.0.0.1"' in engine.log()
