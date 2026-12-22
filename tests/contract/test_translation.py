"""Translation through an OpenAI-compatible server: order, failures, unavailability, recovery."""

import asyncio
import time
from pathlib import Path

from support import (
    LLMStub,
    StreamResult,
    free_port,
    get_health,
    open_stream,
    own_engine_only,
    run_stream,
    running_engine,
    silence,
    start_message,
    tone,
)

from live_interpreter.protocol import (
    Final,
    Message,
    Ready,
    Translation,
    TranslationDelta,
    decode,
)

SENTENCES = (tone(3.2) + silence(0.8)) * 3
LIMIT_MS = 500


def profile(url: str) -> str:
    mt = f"adapter = 'openai', base_url = '{url}', model = 'stub', timeout_ms = {LIMIT_MS}"
    return f"[profiles.llm]\nasr = {{ adapter = 'fake' }}\nmt = {{ {mt} }}\n"


def stream(url: str) -> StreamResult:
    return asyncio.run(run_stream(url, SENTENCES))


async def first_message(url: str) -> Message | None:
    async with open_stream(url) as ws:
        await ws.send(start_message())
        return decode(await ws.recv())


def arrival(result: StreamResult, kind: type, seg: int) -> float:
    for event, at in zip(result.events, result.times, strict=True):
        if isinstance(event, kind) and event.seg == seg:  # type: ignore[attr-defined]
            return at
    raise AssertionError(f"no {kind.__name__} for segment {seg}")


@own_engine_only
def test_ordered_translations_failures_within_the_limit_and_recovery(tmp_path: Path) -> None:
    with LLMStub() as stub, running_engine(tmp_path, "llm", profile(stub.url)) as engine:
        normal = stream(engine.url)
        finals = normal.of(Final)
        assert [t.text for t in normal.of(Translation)] == [f"vi {f.text}" for f in finals]
        assert len(finals) == 3
        for final in finals:  # the words come first, in order, then the whole text
            parts = [
                e
                for e in normal.events
                if isinstance(e, TranslationDelta | Translation) and e.seg == final.seg
            ]
            assert isinstance(parts[-1], Translation) and len(parts) > 1
            begun = "".join(e.text for e in parts[:-1] if isinstance(e, TranslationDelta))
            assert f"vi {final.text}".startswith(begun) and begun
        # the second request carries the first pair as context
        second = next(r for r in stub.requests if r["messages"][-1]["content"] == finals[1].text)
        assert second["messages"][-3:-1] == [
            {"role": "user", "content": finals[0].text},
            {"role": "assistant", "content": f"vi {finals[0].text}"},
        ]

        stub.mode = "stall"
        stalled = stream(engine.url)
        assert len(stalled.of(Final)) == 3
        for translation in stalled.of(Translation):
            assert translation.text is None and translation.error == "timeout"
            waited = arrival(stalled, Translation, translation.seg) - arrival(
                stalled, Final, translation.seg
            )
            assert waited < LIMIT_MS / 1000 + 0.3

        stub.mode = "ok"
        stub.release.set()
        recovered = stream(engine.url)
        assert [t.text for t in recovered.of(Translation)] == [
            f"vi {f.text}" for f in recovered.of(Final)
        ]


@own_engine_only
def test_engine_starts_without_the_translation_server_and_recovers(tmp_path: Path) -> None:
    port = free_port()
    config = profile(f"http://127.0.0.1:{port}/v1")
    with running_engine(tmp_path, "llm", config) as engine:
        health = get_health(engine.url)
        assert health is not None and health["engine"]["mt_available"] is False
        ready = asyncio.run(first_message(engine.url))
        assert isinstance(ready, Ready) and not ready.engine.mt_available
        down = stream(engine.url)
        assert len(down.of(Final)) == 3
        assert {t.error for t in down.of(Translation)} == {"unavailable"}

        with LLMStub(port=port):
            deadline = time.monotonic() + 10
            while not (get_health(engine.url) or {})["engine"]["mt_available"]:
                assert time.monotonic() < deadline, "translation did not come back"
                time.sleep(0.2)
            up = stream(engine.url)
        assert [t.text for t in up.of(Translation)] == [f"vi {f.text}" for f in up.of(Final)]
