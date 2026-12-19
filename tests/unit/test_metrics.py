"""Session metrics: latencies from a controlled clock, reliability counts, no text."""

import json
from pathlib import Path

from live_interpreter.client.metrics import SessionMetrics
from live_interpreter.client.session import Status
from live_interpreter.protocol import EngineInfo, Final, Gap, Partial, Translation


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def test_latencies_and_counts_without_text(tmp_path: Path) -> None:
    clock = Clock()
    metrics = SessionMetrics(clock)
    info = EngineInfo(version="0", profile="gpu", asr="whisper", mt="llm", mt_available=True)
    metrics.on_state(Status("live", "gpu"))
    metrics.on_engine(0, "gpu", info)
    clock.now = 102.0
    metrics.audio("system", 2000)  # session position 0 was spoken at 100.0
    clock.now = 100.6
    metrics.on_event(
        "system", Partial(seg=1, start_ms=0, end_ms=400, text="secret words", stable=0)
    )
    clock.now = 103.0
    metrics.on_event(
        "system", Final(seg=1, start_ms=0, end_ms=2000, text="secret words.", committed_ms=2000)
    )
    clock.now = 103.5
    metrics.on_event("system", Translation(seg=1, text="lời bí mật"))
    clock.now = 103.75
    metrics.shown(1)
    metrics.on_event("system", Translation(seg=2, error="timeout"))
    metrics.on_event("system", Gap(start_ms=5000, end_ms=6500, reason="replay_overflow"))
    metrics.on_state(Status("reconnecting", "gpu"))
    metrics.on_state(Status("live", "local", fallback=True))
    metrics.on_engine(7000, "local", info)

    report = json.loads(metrics.write(tmp_path).read_text(encoding="utf-8"))
    assert report["latency_ms"] == {
        "first_partial": {"p50": 600, "p95": 600, "count": 1},
        "final": {"p50": 1000, "p95": 1000, "count": 1},
        "translation": {"p50": 500, "p95": 500, "count": 1},
        "caption_shown": {"p50": 1750, "p95": 1750, "count": 1},
    }
    assert report["translations"] == {"done": 1, "failed": 1}
    assert (report["failovers"], report["reconnects"]) == (1, 1)
    assert report["gaps"] == {"count": 1, "ms_by_reason": {"replay_overflow": 1500}}
    assert report["dropped_audio_ms"] == 1500
    assert [e["endpoint"] for e in report["engines"]] == ["gpu", "local"]
    text = (tmp_path / "metrics.json").read_text(encoding="utf-8")
    assert "secret" not in text and "mật" not in text


def test_percentiles_over_many_segments() -> None:
    metrics = SessionMetrics(Clock())
    metrics.latency["final"] = [n / 1000 for n in range(1, 101)]
    assert metrics.report()["latency_ms"]["final"] == {"p50": 50, "p95": 95, "count": 100}
    assert metrics.report()["latency_ms"]["first_partial"] is None
