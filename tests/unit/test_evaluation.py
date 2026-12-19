import asyncio
import json
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from support import running_engine

from live_interpreter.cli import main
from live_interpreter.eval.metrics import Received, Sent, Utterance, score, word_error_rate
from live_interpreter.eval.replay import NONSPEECH_S, PAUSE_S, layout, replay
from live_interpreter.eval.report import check
from live_interpreter.protocol import SAMPLE_RATE, Final, Partial

UTTERANCES = [Utterance(1000, 4000, "One bomb exploded."), Utterance(6000, 9000, "Go home now.")]


def final(seg: int, start: int, end: int, text: str) -> Final:
    return Final(seg=seg, start_ms=start, end_ms=end, text=text, committed_ms=end)


def partial(seg: int, start: int, end: int, text: str) -> Partial:
    return Partial(seg=seg, start_ms=start, end_ms=end, text=text, stable=0)


def test_word_error_rate_uses_standard_english_normalisation() -> None:
    assert word_error_rate(["It's a well-known fact."], ["it is a well known fact"]) == 0
    assert word_error_rate(["one two three four"], ["one two tree four"]) == 0.25


def test_score_assigns_finals_to_known_utterances() -> None:
    sent = [Sent(end_ms, end_ms / 1000) for end_ms in range(100, 20_001, 100)]
    received = [
        Received(partial(1, 1100, 1500, "One"), 2.0),
        Received(final(1, 1200, 2600, "One bomb"), 3.5),
        Received(final(2, 2600, 4300, "exploded."), 5.0),  # split utterance, end off by 300
        Received(final(3, 11_000, 11_400, "you"), 11.6),  # nothing was said there
        Received(final(4, 6700, 9100, "Go home now."), 10.0),  # start off by 700
    ]
    result = score(UTTERANCES, received, sent)
    assert result["wer"] == 0
    assert [d["hypothesis"] for d in result["details"]] == ["One bomb exploded.", "Go home now."]
    assert result["time_accuracy"] == 0.5
    assert result["nonspeech_segments"] == 1
    # first text: 1 s and 4 s after the speech start was sent; finals: 1 s after the speech end
    assert result["first_partial_ms"] == {"p50": 2500, "p95": 3850}
    assert result["final_ms"] == {"p50": 1000, "p95": 1000}
    assert score(UTTERANCES, received, None)["final_ms"] is None


def report(**fields: Any) -> dict[str, Any]:
    base = {
        "engine": {"profile": "mac"},
        "pace": "realtime",
        "wer": 0.06,
        "time_accuracy": 0.97,
        "nonspeech_segments": 0,
        "first_partial_ms": {"p50": 1800, "p95": 2600},
        "final_ms": {"p50": 1500, "p95": 3000},
    }
    return base | fields


def failures(found: dict[str, Any], baseline: dict[str, Any] | None = None) -> list[str]:
    return [c.name for c in check(found, baseline) if c.ok is False]


def test_check_passes_within_limits_and_baseline() -> None:
    assert failures(report(), report(wer=0.055)) == []


def test_check_reports_each_exceeded_limit() -> None:
    found = report(
        wer=0.11,
        time_accuracy=0.9,
        nonspeech_segments=2,
        final_ms={"p50": 2100, "p95": 4100},
    )
    assert failures(found) == [
        "time accuracy",
        "non-speech segments",
        "word error rate",
        "final p50 ms",
        "final p95 ms",
    ]


def test_check_reports_regression_over_one_point() -> None:
    assert failures(report(wer=0.071), report(wer=0.06)) == ["word error rate against baseline"]
    assert failures(report(wer=0.07), report(wer=0.06)) == []


def test_check_skips_latency_for_fast_replays(tmp_path: Path) -> None:
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report(pace="fast", final_ms=None)))
    assert main(["eval", "check", str(path), "--baseline", str(path)]) == 0
    path.write_text(json.dumps(report(wer=0.2)))
    assert main(["eval", "check", str(path), "--baseline", str(path)]) == 1


def test_layout_places_speech_and_nonspeech_at_known_positions() -> None:
    lead = np.zeros(SAMPLE_RATE // 2, dtype=np.float32)
    voice = np.full(SAMPLE_RATE, 0.01, dtype=np.float32)
    clips = [(np.concatenate([lead, voice, lead]), f"s{i}") for i in range(6)]
    built = layout(clips)
    starts = [u.start_ms for u in built.utterances]
    assert starts[0] == 1500 and all(u.end_ms - u.start_ms == 1000 for u in built.utterances)
    step = 2000 + PAUSE_S * 1000
    assert starts[1] - starts[0] == step
    assert starts[2] - starts[1] == step + (NONSPEECH_S + PAUSE_S) * 1000
    assert [kind for *_, kind in built.nonspeech] == ["music", "silence"]
    for start, end, _ in built.nonspeech:
        assert all(u.end_ms <= start or u.start_ms >= end for u in built.utterances)
    audio = np.frombuffer(built.pcm, "<i2")
    music = built.nonspeech[0]
    assert np.abs(audio[music[0] * 16 : music[1] * 16]).max() > 5000


@pytest.mark.parametrize("realtime", [False, True])
def test_replay_against_the_fake_engine(tmp_path: Path, realtime: bool) -> None:
    tone = 0.5 * np.sin(np.arange(int(1.6 * SAMPLE_RATE)) * 0.1).astype(np.float32)
    built = layout([(tone, "m1 m2 m3 m4.")])
    with running_engine(tmp_path) as engine:
        result = asyncio.run(replay(engine.url, None, built.pcm[: 4 * SAMPLE_RATE * 2], realtime))
    metrics = score(built.utterances, result.received, result.sent)
    assert result.engine.profile == "fake"
    assert metrics["details"][0]["hypothesis"]
    assert (metrics["final_ms"] is not None) == realtime
