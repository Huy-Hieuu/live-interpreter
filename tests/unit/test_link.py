"""EngineLink against a scripted fake server."""

import asyncio
import itertools
from collections.abc import Awaitable, Callable

import pytest
from websockets.asyncio.server import ServerConnection, serve

from live_interpreter.client.audio import Frame
from live_interpreter.client.endpoints import Connection, NoEngine
from live_interpreter.client.link import Connected, EngineLink, FixedEndpoint, LinkError
from live_interpreter.protocol import (
    Closed,
    EngineInfo,
    Error,
    Final,
    Gap,
    Message,
    Partial,
    Ready,
    Start,
    Stats,
    Stop,
    Translation,
    decode,
    encode,
)

Script = Callable[[ServerConnection, "Recorder"], Awaitable[None]]
READY = Ready(
    stream="s1", engine=EngineInfo(version="0", profile="scripted", asr="none", mt_available=False)
)


class Recorder:
    def __init__(self) -> None:
        self.starts: list[Start] = []
        self.audio = bytearray()


def frames(start_ms: int, count: int) -> list[Frame]:
    return [Frame("test", start_ms + i * 100, bytes(3200)) for i in range(count)]


async def until_stop(
    ws: ServerConnection,
    rec: Recorder,
    on_audio: Callable[[int], Awaitable[None]] | None = None,
) -> None:
    """Record audio until stop, then close the stream."""
    async for frame in ws:
        if isinstance(frame, bytes):
            rec.audio += frame
            if on_audio:
                await on_audio(len(rec.audio))
        elif isinstance(decode(frame), Stop):
            await ws.send(encode(Closed(reason="stopped")))
            return


async def with_server(script: Script, body: Callable[[str, Recorder], Awaitable[None]]) -> Recorder:
    rec = Recorder()

    async def handler(ws: ServerConnection) -> None:
        start = decode(await ws.recv())
        assert isinstance(start, Start)
        rec.starts.append(start)
        await script(ws, rec)

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        await asyncio.wait_for(body(f"ws://127.0.0.1:{port}", rec), 10)
    return rec


async def drain(
    link: EngineLink, on_event: Callable[[Message | Connected], None] | None = None
) -> list[Message | Connected]:
    task = asyncio.create_task(link.run())
    events: list[Message | Connected] = []
    async for event in link.events():
        events.append(event)
        if on_event:
            on_event(event)
    await task
    return events


def test_buffer_is_trimmed_by_the_committed_position() -> None:
    async def script(ws: ServerConnection, rec: Recorder) -> None:
        await ws.send(encode(READY))

        async def on_audio(received: int) -> None:
            if received == 32000:  # one second
                await ws.send(encode(Stats(received_ms=1000, committed_ms=450, lag_ms=0)))

        await until_stop(ws, rec, on_audio)

    async def body(url: str, rec: Recorder) -> None:
        link = EngineLink(FixedEndpoint(url), itertools.count(1).__next__)
        for frame in frames(0, 10):
            await link.put(frame)
        seen: list[tuple[int, int]] = []

        def on_event(event: Message | Connected) -> None:
            if isinstance(event, Stats):
                # frames that end at or before 450 ms are gone; the frame across it stays
                seen.append((link.buffer[0].position_ms, link.buffered_ms))
                link.finish()

        await drain(link, on_event)
        assert seen == [(400, 600)]

    asyncio.run(with_server(script, body))


def test_buffer_bound_drops_oldest_unsent_audio_with_a_gap() -> None:
    async def script(ws: ServerConnection, rec: Recorder) -> None:
        await ws.send(encode(READY))
        await until_stop(ws, rec)

    events: list[Message | Connected] = []

    async def body(url: str, rec: Recorder) -> None:
        link = EngineLink(FixedEndpoint(url), itertools.count(1).__next__)
        for frame in frames(0, 700):  # 70 s while no stream is open
            await link.put(frame)
        assert link.buffered_ms == 60_000
        link.finish()
        events.extend(await drain(link))

    rec = asyncio.run(with_server(script, body))
    assert events[0] == Gap(start_ms=0, end_ms=10_000, reason="replay_overflow")
    assert isinstance(events[1], Connected) and events[1].offset_ms == 10_000
    # the stream starts after the gap, so engine timestamps stay on the session timeline
    assert rec.starts[0].offset_ms == 10_000
    assert len(rec.audio) == 600 * 3200


def test_lost_input_is_a_gap_and_a_new_stream() -> None:
    async def script(ws: ServerConnection, rec: Recorder) -> None:
        await ws.send(encode(READY))
        await until_stop(ws, rec)

    events: list[Message | Connected] = []

    async def body(url: str, rec: Recorder) -> None:
        link = EngineLink(FixedEndpoint(url), itertools.count(1).__next__)
        for frame in frames(0, 5) + frames(1300, 5):  # the capture helper restarted
            await link.put(frame)
        link.finish()
        events.extend(await drain(link))

    rec = asyncio.run(with_server(script, body))
    assert events[0] == Gap(start_ms=500, end_ms=1300, reason="capture")
    assert [start.offset_ms for start in rec.starts] == [0, 1300]
    assert len(rec.audio) == 10 * 3200


def test_fast_mode_waits_for_space_instead_of_dropping() -> None:
    async def scenario() -> EngineLink:
        link = EngineLink(FixedEndpoint("ws://127.0.0.1:9"), itertools.count(1).__next__, fast=True)
        for frame in frames(0, 600):
            await link.put(frame)
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(link.put(frames(60_000, 1)[0]), 0.2)
        return link

    link = asyncio.run(scenario())
    assert link.dropped is None and link.buffered_ms == 60_000


def test_engine_segments_map_to_session_identifiers() -> None:
    async def script(ws: ServerConnection, rec: Recorder) -> None:
        await ws.send(encode(READY))
        await ws.recv()  # first audio
        for msg in [
            Partial(seg=1, start_ms=0, end_ms=400, text="a1", stable=0),
            Final(seg=1, start_ms=0, end_ms=800, text="a1 a2.", committed_ms=800),
            Partial(seg=2, start_ms=900, end_ms=1000, text="b3", stable=0),
            Final(seg=2, start_ms=900, end_ms=1000, text="b3.", committed_ms=1000),
            Translation(seg=1, text=".2a 1a"),
            Translation(seg=2, error="failed"),
        ]:
            await ws.send(encode(msg))
        await until_stop(ws, rec)

    ids = itertools.count(7)  # segments 1 to 6 went to another source of the session
    segs: list[list[int]] = []

    async def body(url: str, rec: Recorder) -> None:
        for _ in range(2):  # a second link of the same session continues the numbering
            link = EngineLink(FixedEndpoint(url), ids.__next__)
            await link.put(frames(0, 1)[0])
            link.finish()
            events = await drain(link)
            segs.append([e.seg for e in events if isinstance(e, Partial | Final | Translation)])

    asyncio.run(with_server(script, body))
    assert segs == [[7, 7, 8, 8, 7, 8], [9, 9, 10, 10, 9, 10]]


@pytest.mark.parametrize("after_ready", [False, True])
def test_fatal_errors_end_the_link_with_the_reason(after_ready: bool) -> None:
    async def script(ws: ServerConnection, rec: Recorder) -> None:
        if after_ready:
            await ws.send(encode(READY))
            await ws.recv()
        await ws.send(encode(Error(code="unsupported_language", message="No.", fatal=True)))
        await ws.send(encode(Closed(reason="error")))

    async def body(url: str, rec: Recorder) -> None:
        link = EngineLink(FixedEndpoint(url), itertools.count(1).__next__)
        await link.put(frames(0, 1)[0])
        with pytest.raises(LinkError, match=r"No\. \(unsupported_language\)"):
            await drain(link)

    asyncio.run(with_server(script, body))


def test_unreachable_engine_is_a_link_error() -> None:
    async def scenario() -> None:
        link = EngineLink(FixedEndpoint("ws://127.0.0.1:9"), itertools.count(1).__next__)
        await link.put(frames(0, 1)[0])
        with pytest.raises(LinkError, match="connection to the engine failed"):
            await drain(link)

    asyncio.run(scenario())


class Outage:
    """No engine until `back` is set; then the scripted server, again after each failure."""

    def __init__(self, url: str) -> None:
        self.connection = Connection("test", url, None)
        self.back = asyncio.Event()
        self.failures: list[str] = []

    async def current(self) -> Connection:
        await self.back.wait()
        return self.connection

    async def failed(self, connection: Connection, reason: str) -> None:
        self.failures.append(reason)


@pytest.mark.parametrize(("outage_s", "gap"), [(20, None), (90, (0, 30_000))])
def test_outage_keeps_the_last_60_seconds(outage_s: int, gap: tuple[int, int] | None) -> None:
    async def script(ws: ServerConnection, rec: Recorder) -> None:
        await ws.send(encode(READY))
        await until_stop(ws, rec)

    events: list[Message | Connected] = []

    async def body(url: str, rec: Recorder) -> None:
        engines = Outage(url)
        link = EngineLink(engines, itertools.count(1).__next__)
        draining = asyncio.create_task(drain(link))
        for frame in frames(0, outage_s * 10):  # captured while no engine is available
            await link.put(frame)
        await asyncio.sleep(0.05)
        engines.back.set()
        link.finish()
        events.extend(await draining)

    rec = asyncio.run(with_server(script, body))
    gaps = [(e.start_ms, e.end_ms, e.reason) for e in events if isinstance(e, Gap)]
    kept_ms = min(outage_s * 1000, 60_000)
    assert gaps == ([] if gap is None else [(*gap, "replay_overflow")])
    assert [s.offset_ms for s in rec.starts] == [outage_s * 1000 - kept_ms]
    assert len(rec.audio) == kept_ms * 32


def test_failed_stream_replays_from_the_committed_position() -> None:
    connections: list[int] = []

    async def script(ws: ServerConnection, rec: Recorder) -> None:
        connections.append(len(rec.audio))
        await ws.send(encode(READY))
        if len(connections) == 1:
            while len(rec.audio) < 32_000:  # one second
                rec.audio += await ws.recv()  # type: ignore[operator]
            await ws.send(encode(Final(seg=1, start_ms=0, end_ms=450, text="a.", committed_ms=450)))
            await ws.close()  # gone before the translation
            return
        await until_stop(ws, rec)

    events: list[Message | Connected] = []
    engines: list[Outage] = []

    async def body(url: str, rec: Recorder) -> None:
        engines.append(Outage(url))
        engines[0].back.set()
        link = EngineLink(engines[0], itertools.count(1).__next__)
        for frame in frames(0, 10):
            await link.put(frame)
        link.finish()
        events.extend(await drain(link))

    rec = asyncio.run(with_server(script, body))
    assert len(engines[0].failures) == 1
    assert [s.offset_ms for s in rec.starts] == [0, 450]
    # 1000 ms on the first stream, then the 550 ms after the committed position again
    assert len(rec.audio) - connections[1] == 550 * 32
    assert [type(e).__name__ for e in events] == ["Connected", "Final", "Translation", "Connected"]
    assert events[2] == Translation(seg=1, error="engine_failed")
    assert isinstance(events[3], Connected) and events[3].offset_ms == 450


def test_stopping_without_an_engine_turns_the_pending_audio_into_a_gap() -> None:
    class Stopped:
        async def current(self) -> Connection:
            raise NoEngine

        async def failed(self, connection: Connection, reason: str) -> None:
            raise AssertionError

    async def scenario() -> list[Message | Connected]:
        link = EngineLink(Stopped(), itertools.count(1).__next__)
        for frame in frames(2000, 5):
            await link.put(frame)
        link.finish()
        return await drain(link)

    assert asyncio.run(scenario()) == [Gap(start_ms=2000, end_ms=2500, reason="no_engine")]
