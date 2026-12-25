"""The voice replay of the evaluation: spoken lines through a complete session and the panel."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import soundfile

pytest.importorskip("PySide6")

from support import copilot_config, tone  # noqa: E402

from live_interpreter.config import load_config  # noqa: E402
from live_interpreter.eval.copilot import voice  # noqa: E402
from live_interpreter.eval.copilot.scenario import parse  # noqa: E402
from live_interpreter.eval.copilot.score import judge_timing  # noqa: E402

SCENARIO = """
fictional = true
title = "A question"
loudspeakers = true
[[lines]]
them = "How many clusters do you run?"
moment = { kind = "question", parts = ["three"] }
[[lines]]
me = "We run three."
"""


@pytest.fixture
def tones(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fake recogniser hears a word per 400 ms; no voice of macOS is needed."""

    def spoken(text: str, voice: str, folder: Path) -> np.ndarray:
        return np.frombuffer(tone(3.2, amplitude=0.52), "<i2").astype(np.float32) / 32768

    monkeypatch.setattr(voice, "_spoken", spoken)


def test_lines_keep_their_pauses_and_the_microphone_hears_loudspeakers(
    tones: None, tmp_path: Path
) -> None:
    scenario = parse("question", SCENARIO)
    timed, paths = voice.speak(scenario, tmp_path)
    first, second = timed.lines
    assert first.end_ms - first.start_ms == 3200
    pause = scenario.lines[1].start_ms - scenario.lines[0].end_ms
    assert second.start_ms - first.end_ms == pause
    them, me = (soundfile.read(str(paths[who]), dtype="float32")[0] for who in ("them", "me"))
    assert len(them) == len(me)
    during = slice(16 * (first.start_ms + 200), 16 * first.end_ms)
    assert 0.2 < np.abs(me[during]).max() / np.abs(them[during]).max() < 0.4
    assert not them[16 * second.start_ms :].any() and me[16 * second.start_ms :].any()


def test_a_suggestion_is_timed_on_the_panel(
    tones: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(voice, "TAIL_S", 3)
    scenario = replace(parse("question", SCENARIO), loudspeakers=False)
    timed, paths = voice.speak(scenario, tmp_path)
    path = copilot_config(tmp_path, "ok")
    config = replace(load_config(path), data_dir=tmp_path / "data")
    shown, session = voice.replay(timed, paths, config, path)
    assert "I can do that." in [s.say for s in shown]
    [judged, *_] = judge_timing(timed, shown).judged
    assert judged.latency_ms is not None and -3000 < judged.latency_ms < 5000
    assert session.copilot and session.copilot.report()["counts"]["shown"] == len(shown)
