"""Concurrent streams, overload, logging and long sessions."""

import asyncio
import json
import re
import subprocess
from pathlib import Path

import pytest
from support import (
    StreamResult,
    open_stream,
    own_engine_only,
    run_stream,
    running_engine,
    silence,
    start_message,
    tone,
)
from websockets.asyncio.server import serve

from live_interpreter.config import AdapterSpec, Profile
from live_interpreter.engine import stream
from live_interpreter.engine.models import ModelHost
from live_interpreter.engine.server import Engine
from live_interpreter.protocol import (
    Closed,
    Final,
    Gap,
    Partial,
    Ready,
    Stats,
    Stop,
    decode,
    encode,
)

SENTENCES = (tone(3.2) + silence(0.8)) * 3


def words_of(finals: list[Final]) -> set[str]:
    return {w for f in finals for w in f.text.split()}


def test_concurrent_streams_are_isolated(url_token: tuple[str, str | None]) -> None:
    url, token = url_token
    quiet, loud = tone(3.2, amplitude=0.3) + silence(0.8), tone(3.2, amplitude=0.9) + silence(0.8)

    async def both() -> tuple[list[Final], list[Final]]:
        a, b = await asyncio.gather(
            run_stream(url, quiet * 3, token, chunk_ms=200, realtime=False),
            run_stream(url, loud * 3, token, chunk_ms=50, realtime=False, offset_ms=1_000_000),
        )
        return a.of(Final), b.of(Final)

    finals_a, finals_b = asyncio.run(both())
    assert finals_a and finals_b
    assert finals_a[0].start_ms < 1_000_000 <= finals_b[0].start_ms
    assert [f.seg for f in finals_a] == list(range(1, len(finals_a) + 1))
    assert [f.seg for f in finals_b] == list(range(1, len(finals_b) + 1))
    # neither stream's text appears in the other's
    assert not words_of(finals_a) & words_of(finals_b)


@own_engine_only
def test_lag_reduces_partials_without_losing_finals(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stream, "STATS_INTERVAL_S", 0.2)

    async def replay(delay_ms: int) -> StreamResult:
        profile = Profile("fake", AdapterSpec("fake", {"delay_ms": delay_ms}), None)
        engine = Engine(ModelHost(profile), token=None)
        await engine.host.load()
        engine.state = "ready"
        async with serve(engine.handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            return await run_stream(f"ws://127.0.0.1:{port}", tone(6.4), realtime=True)

    async def compare() -> tuple[StreamResult, StreamResult]:
        return await asyncio.gather(replay(0), replay(120))

    fast, slow = asyncio.run(compare())
    assert len(slow.of(Partial)) < len(fast.of(Partial))
    assert slow.of(Final) == fast.of(Final) and len(slow.of(Final)) == 2
    lag = [stats.lag_ms for stats in slow.of(Stats)]
    assert max(lag) > lag[0] + 500
    assert lag[-1] == 0


@own_engine_only
def test_overload_drops_oldest_audio_with_an_exact_gap(tmp_path: Path) -> None:
    # A recogniser ten times faster than real time, fed 200 s at once: the 120 s input
    # buffer overflows, and the stop budget runs out before the rest is processed.
    config = "[profiles.slow]\nasr = { adapter = 'fake', delay_ms = 100 }\n"
    with running_engine(tmp_path, profile="slow", config=config) as engine:
        result = asyncio.run(run_stream(engine.url, tone(200), chunk_ms=1000, timeout=30))
    gaps = result.of(Gap)
    assert any(g.reason == "overload" for g in gaps)
    # Continuous speech: finals and gaps tile the whole timeline with no overlap or hole.
    spans = sorted([(f.start_ms, f.end_ms) for f in result.of(Final)])
    spans = sorted(spans + [(g.start_ms, g.end_ms) for g in gaps])
    assert spans[0][0] == 0 and spans[-1][1] == 200_000
    for (_, end), (start, _) in zip(spans, spans[1:], strict=False):
        assert start == end
    # The committed position covers the gaps too.
    assert result.of(Stats)[-1].committed_ms == 200_000
    assert isinstance(result.events[-1], Closed)


@own_engine_only
def test_logs_summarise_streams_without_text(tmp_path: Path) -> None:
    with running_engine(tmp_path) as engine:
        result = asyncio.run(run_stream(engine.url, SENTENCES))
        engine.proc.terminate()
        engine.proc.wait(timeout=10)
        log = engine.log()
    words = words_of(result.of(Final))
    assert words
    for word in words:
        assert not re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", log), word
    summaries = [json.loads(line) for line in log.splitlines() if '"stream_closed"' in line]
    assert len(summaries) == 1
    summary = summaries[0]
    assert summary["reason"] == "stopped"
    assert summary["audio_s"] == 12.0
    assert summary["segments"] == len(result.of(Final))
    assert {"speech_s", "rtf", "asr", "mt", "failed_translations", "gaps"} <= summary.keys()


def rss_kb(pid: int) -> int:
    return int(subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True).stdout)


@own_engine_only
def test_four_hour_session_memory_stops_growing(tmp_path: Path) -> None:
    """Replay four hours of speech as fast as the engine takes it, pacing by the committed
    position so nothing is dropped, and sample the engine's memory every hour of audio."""
    hours = 4
    chunk = tone(3.2) + silence(0.8)  # 4 s
    chunk_ms = 4000
    total_chunks = hours * 3600_000 // chunk_ms

    with running_engine(tmp_path) as engine:

        async def replay() -> tuple[list[int], int, list[str]]:
            samples: list[int] = []
            committed = 0
            finals = 0
            reasons: list[str] = []
            advanced = asyncio.Event()
            async with open_stream(engine.url) as ws:
                await ws.send(start_message())
                assert isinstance(decode(await ws.recv()), Ready)

                async def read() -> None:
                    nonlocal committed, finals
                    async for frame in ws:
                        msg = decode(frame)
                        if isinstance(msg, Final | Stats):
                            committed = msg.committed_ms
                            finals += isinstance(msg, Final)
                            advanced.set()
                        elif isinstance(msg, Gap):
                            reasons.append(msg.reason)
                        elif isinstance(msg, Closed):
                            return

                reader = asyncio.create_task(read())
                for i in range(total_chunks):
                    while i * chunk_ms - committed > 60_000:
                        advanced.clear()
                        await advanced.wait()
                    await ws.send(chunk)
                    if (i + 1) % (3600_000 // chunk_ms) == 0:
                        samples.append(rss_kb(engine.proc.pid))
                await ws.send(encode(Stop()))
                async with asyncio.timeout(30):
                    await reader
            return samples, finals, reasons

        samples, finals, gap_reasons = asyncio.run(replay())
    assert finals == hours * 3600 // 4  # one sentence of eight words per 4 s chunk
    assert gap_reasons == []
    growth_kb = samples[-1] - samples[1]
    print(f"engine RSS by hour of audio (KiB): {samples}")
    assert growth_kb < 10 * 1024, samples
