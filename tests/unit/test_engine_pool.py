"""EnginePool with fake endpoints: ready, slow, dead and loading engines, and a fake clock
that decides which health checks answer within the 3-second limit."""

import asyncio
from pathlib import Path
from typing import Any

import pytest
from support import write_config

from live_interpreter.client import endpoints
from live_interpreter.client.endpoints import (
    PROBE_TIMEOUT_S,
    EndpointError,
    EnginePool,
    NoEngine,
)
from live_interpreter.client.status import Status
from live_interpreter.config import Config, load_config

GPU, LAN = "ws://10.0.0.2:9443", "ws://127.0.0.1:9444"


class FakeEndpoints:
    """Each URL answers its health check after `delay` seconds with `state`, or never."""

    def __init__(self) -> None:
        self.engines: dict[str, tuple[float, str] | None] = {}
        self.probes: list[tuple[str, float]] = []

    def set(self, url: str, engine: tuple[float, str] | None) -> None:
        self.engines[url] = engine

    async def probe(self, url: str, timeout: float) -> dict[str, Any] | None:
        self.probes.append((url, timeout))
        engine = self.engines.get(url)
        if engine is None or engine[0] > timeout:  # dead, or slower than the limit
            return None
        return {"state": engine[1]}


def two_endpoints(tmp_path: Path) -> Config:
    tables = f'[endpoints.gpu]\nurl = "{GPU}"\n[endpoints.lan]\nurl = "{LAN}"\n'
    return load_config(write_config(tmp_path, tables, 'endpoints = ["gpu", "lan"]\n'))


def pool(config: Config, fake: FakeEndpoints, states: list[Status]) -> EnginePool:
    return EnginePool(config, None, states.append, fake.probe, retry_delays_s=(0.01,))


def fakes(gpu: tuple[float, str] | None, lan: tuple[float, str] | None) -> FakeEndpoints:
    fake = FakeEndpoints()
    fake.set(GPU, gpu)
    fake.set(LAN, lan)
    return fake


def test_preferred_endpoint_ready_is_used(tmp_path: Path) -> None:
    fake, states = fakes((0.2, "ready"), (0.1, "ready")), []
    connection = asyncio.run(pool(two_endpoints(tmp_path), fake, states).start())
    assert (connection.endpoint, connection.url) == ("gpu", GPU)
    assert fake.probes == [(GPU, PROBE_TIMEOUT_S)]  # the second one is not even asked
    assert states == [Status("live", "gpu")]


@pytest.mark.parametrize("gpu", [None, (5.0, "ready"), (0.1, "loading")])
def test_unreachable_slow_or_loading_preferred_endpoint_falls_back(
    tmp_path: Path, gpu: tuple[float, str] | None
) -> None:
    fake, states = fakes(gpu, (2.9, "ready")), []
    connection = asyncio.run(pool(two_endpoints(tmp_path), fake, states).start())
    assert connection.endpoint == "lan"
    assert states == [Status("live", "lan", fallback=True)]
    assert states[0].describe() == "live on lan (fallback)"


def test_no_ready_endpoint_at_the_start_is_an_error(tmp_path: Path) -> None:
    fake = fakes(None, (0.1, "loading"))
    with pytest.raises(EndpointError, match=r"gpu at ws://10\.0\.0\.2:9443 does not answer"):
        asyncio.run(pool(two_endpoints(tmp_path), fake, []).start())


def test_only_a_local_endpoint_asks_no_other_machine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started: list[str] = []

    class Managed(FakeManaged):
        async def start(self) -> str:
            started.append(self.profile)
            return await super().start()

    monkeypatch.setattr(endpoints, "ManagedEngine", Managed)
    fake, states = FakeEndpoints(), []
    connection = asyncio.run(pool(load_config(write_config(tmp_path)), fake, states).start())
    assert (connection.endpoint, started, fake.probes) == ("local", ["fake"], [])


def test_failover_sticks_to_the_fallback_and_the_next_session_starts_over(
    tmp_path: Path,
) -> None:
    fake, states = fakes((0.1, "ready"), (0.1, "ready")), []
    config = two_endpoints(tmp_path)

    async def scenario() -> None:
        engines = pool(config, fake, states)
        gpu = await engines.start()
        fake.set(GPU, None)
        await engines.failed(gpu, "connection closed")
        await engines.failed(gpu, "connection closed")  # a second link reports it too
        assert (await engines.current()).endpoint == "lan"
        fake.set(GPU, (0.1, "ready"))  # the preferred endpoint is back
        assert (await engines.current()).endpoint == "lan"
        assert (await pool(config, fake, []).start()).endpoint == "gpu"

    asyncio.run(scenario())
    assert states == [
        Status("live", "gpu"),
        Status("reconnecting", "gpu", detail="connection closed"),
        Status("live", "lan", fallback=True),
    ]


def test_all_endpoints_down_keeps_trying_until_one_is_back(tmp_path: Path) -> None:
    fake, states = fakes((0.1, "ready"), None), []

    async def scenario() -> None:
        engines = pool(two_endpoints(tmp_path), fake, states)
        gpu = await engines.start()
        fake.set(GPU, None)
        recovering = asyncio.create_task(engines.failed(gpu, "timed out"))
        await asyncio.sleep(0)
        waiting = asyncio.create_task(engines.current())  # a link waiting for an engine
        while len(fake.probes) < 7:  # three rounds of retries
            await asyncio.sleep(0.01)
        assert not waiting.done()
        fake.set(GPU, (0.1, "ready"))
        await recovering
        assert (await waiting).endpoint == "gpu"

    asyncio.run(scenario())
    assert [s.state for s in states] == ["live", "reconnecting", "interrupted", "live"]
    assert states[-1] == Status("live", "gpu")  # back on the preferred one, not a fallback


def test_stopping_while_no_engine_is_available(tmp_path: Path) -> None:
    fake = fakes((0.1, "ready"), None)

    async def scenario() -> None:
        engines = pool(two_endpoints(tmp_path), fake, [])
        gpu = await engines.start()
        fake.set(GPU, None)
        recovering = asyncio.create_task(engines.failed(gpu, "lost"))
        await asyncio.sleep(0.05)
        engines.stop()
        await recovering
        with pytest.raises(NoEngine):
            await engines.current()

    asyncio.run(scenario())


class FakeManaged:
    """A managed engine that starts at once; `crash` makes it look dead."""

    instances: list["FakeManaged"] = []

    def __init__(self, profile: str, *_: object) -> None:
        self.profile = profile
        self.url: str | None = None
        self.alive = False
        FakeManaged.instances.append(self)

    @property
    def running(self) -> bool:
        return self.alive

    async def start(self) -> str:
        self.alive = True
        self.url = f"ws://127.0.0.1:{len(FakeManaged.instances)}"
        return self.url

    async def kill(self) -> None:
        self.alive = False

    async def stop(self) -> None:
        self.alive = False


def test_crashed_local_engine_is_restarted_three_times(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(endpoints, "ManagedEngine", FakeManaged)
    FakeManaged.instances = []
    states: list[Status] = []

    async def scenario() -> None:
        engines = pool(load_config(write_config(tmp_path)), FakeEndpoints(), states)
        connection = await engines.start()
        for _ in range(3):
            await engines.failed(connection, "the engine exited")
            connection = await engines.current()
        assert len(FakeManaged.instances) == 4 and connection.url == "ws://127.0.0.1:4"
        await engines.failed(connection, "the engine exited")
        with pytest.raises(EndpointError, match="failed 3 times"):
            await engines.current()

    asyncio.run(scenario())
    assert [s.describe() for s in states[:3]] == [
        "live on local",
        "reconnecting: engine local lost",
        "live on local",
    ]
