"""Speech activity events. The fake profile has no voice activity detection, so an engine in
this process gets one that judges by loudness."""

import asyncio
from typing import Any

import pytest
from support import StreamResult, run_stream, silence, tone
from websockets.asyncio.server import serve

from live_interpreter.config import load_config
from live_interpreter.engine import stream
from live_interpreter.engine.models import ModelHost
from live_interpreter.engine.pipeline.vad import VoiceActivity
from live_interpreter.engine.server import Engine
from live_interpreter.protocol import Activity, Final, Partial


class Loudness:
    def new_stream(self, position: int = 0) -> VoiceActivity:
        return VoiceActivity(lambda frame: float(frame.max() > 0.1), position)


def interpret(pcm: bytes, **kwargs: Any) -> StreamResult:
    async def exercise() -> StreamResult:
        host = ModelHost(load_config().profiles["fake"])
        await host.load()
        host.vad_model = Loudness()  # type: ignore[assignment]
        engine = Engine(host, token=None)
        engine.state = "ready"
        async with serve(engine.handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            return await run_stream(f"ws://127.0.0.1:{port}", pcm, translate=False, **kwargs)

    return asyncio.run(exercise())


def activity(result: StreamResult) -> list[tuple[bool, int]]:
    return [(e.speaking, round(e.at_ms, -2)) for e in result.of(Activity)]


def test_the_words_come_before_the_pause_and_the_final_after_it() -> None:
    result = interpret(silence(1) + tone(2) + silence(2), realtime=True, offset_ms=5000)
    assert activity(result) == [(True, 6000), (False, 8000)]
    pause = next(e for e in result.of(Activity) if not e.speaking)
    (final,) = result.of(Final)
    before = result.events[: result.events.index(pause)]
    assert [e.text for e in before if isinstance(e, Partial)][-1] == final.text
    assert result.events.index(final) > result.events.index(pause)


def test_a_pause_of_300_ms_does_not_close_the_segment() -> None:
    result = interpret(tone(1.2) + silence(0.3) + tone(1.2) + silence(1), realtime=True)
    assert activity(result) == [(True, 0), (False, 1200), (True, 1500), (False, 2700)]
    (final,) = result.of(Final)
    assert final.start_ms < 100 and abs(final.end_ms - 2700) < 100


def test_finals_are_the_same_without_the_events(monkeypatch: pytest.MonkeyPatch) -> None:
    """An engine that falls behind leaves out the pauses."""
    pcm = tone(1.2) + silence(0.3) + tone(2) + silence(1) + tone(1) + silence(1)
    complete = interpret(pcm)
    monkeypatch.setattr(stream.Stream, "_behind", lambda self: True)
    behind = interpret(pcm)
    assert behind.of(Final) == complete.of(Final)
    assert all(e.speaking for e in behind.of(Activity))
