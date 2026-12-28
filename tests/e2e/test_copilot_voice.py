"""The voice replay of the evaluation: spoken lines through the live app. A small script stands in
for the app of macOS; the brain that it starts is the real one."""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import soundfile
from support import copilot_config, tone

from live_interpreter.config import CONFIG_ENV
from live_interpreter.eval.copilot import voice
from live_interpreter.eval.copilot.scenario import parse
from live_interpreter.eval.copilot.score import judge_timing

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
# Starts the brain and hears the question for it, as native/app does
APP = """
import json, signal, subprocess, sys, threading, time
setup = json.load(open(sys.argv[sys.argv.index("--setup") + 1]))
brain = subprocess.Popen(setup["brain"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
def send(**message):
    brain.stdin.write(json.dumps(message) + "\\n")
    brain.stdin.flush()
def end(*_):
    brain.stdin.close()
    sys.exit(brain.wait())
while not json.loads(brain.stdout.readline()).get("ready"):
    pass
threading.Thread(target=lambda: [None for _ in brain.stdout], daemon=True).start()
signal.signal(signal.SIGTERM, end)
send(do="start", notes=sys.argv[sys.argv.index("--start") + 1])
print("app: listening", time.time(), file=sys.stderr, flush=True)
time.sleep(4.2)
line = dict(seg=0, text="How many clusters do you run?", final=True, start=1000, end=4200, db=-20)
send(hear="them", **line)
time.sleep(60)
"""


@pytest.fixture
def tones(monkeypatch: pytest.MonkeyPatch) -> None:
    """No voice of macOS is needed."""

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


def test_a_suggestion_is_timed_on_its_way_to_the_page(
    tones: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = tmp_path / "app.py"
    app.write_text(APP)
    monkeypatch.setattr(voice, "APP", [sys.executable, str(app)])
    monkeypatch.setattr(voice, "TAIL_S", 1)
    translate = '[live]\ntranslate = "stub"\n'
    path = copilot_config(tmp_path, "ok")
    path.write_text(path.read_text() + translate)
    monkeypatch.setenv(CONFIG_ENV, str(path))
    voice.app_config(tmp_path, "stub", {})
    scenario = replace(parse("question", SCENARIO), loudspeakers=False)
    timed, paths = voice.speak(scenario, tmp_path)
    played = voice.replay(timed, paths, tmp_path)
    [judged] = judge_timing(timed, played.shown).judged
    assert (judged.shown.say, judged.verdict) == ("I can do that.", "helpful")
    assert judged.latency_ms is not None and 0 <= judged.latency_ms < 3000
    assert played.report["copilot"]["counts"]["shown"] == 1
    assert played.session and (played.session / "transcript.md").is_file()
