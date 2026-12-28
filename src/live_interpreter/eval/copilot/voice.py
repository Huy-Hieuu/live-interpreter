"""Plays a scenario as speech, one audio file for each side, in real time through the live app:
its recognition, its brain and its page. No sound is played and no microphone is opened."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import soundfile

from live_interpreter.client.copilot import consent
from live_interpreter.client.copilot.models.factory import create_model
from live_interpreter.client.copilot.prompt import FOLLOW
from live_interpreter.client.live.install import SOURCE, setup
from live_interpreter.config import Config, load_config, render_toml
from live_interpreter.protocol import SAMPLE_RATE

from .replay import TAIL_S, Shown
from .scenario import ME, THEM, Line, Scenario
from .simulate import ECHO_DELAY_MS

# Not the installed app: that one belongs to the user
APP = [str(SOURCE / ".build" / "release" / "LiveInterpreter")]
START_S = 90.0  # macOS may have to load its speech recognition
STOP_S = 15.0
# Voices that come with macOS. He has an accent, and the other side is a different person in
# each scenario.
MY_VOICE = "Aman"
VOICES = ("Samantha", "Daniel", "Karen", "Moira", "Tessa")
ECHO = 0.3  # of the loudspeakers in the microphone
AUDIBLE = 0.01
NOTES = "scenario"
_LISTENING = re.compile(r"^app: listening ([\d.]+)$", re.MULTILINE)


class VoiceError(Exception):
    pass


def _spoken(text: str, voice: str, folder: Path) -> np.ndarray:
    """Without the silence that the voice adds at both ends."""
    path = folder / "line.wav"
    command = ["say", "-v", voice, "-o", str(path), "--data-format=LEI16@16000", "--", text]
    try:
        subprocess.run(command, check=True, capture_output=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise VoiceError(f"cannot speak with the voice {voice}: {exc}") from None
    samples = soundfile.read(str(path), dtype="float32")[0]
    loud = np.flatnonzero(np.abs(samples) > AUDIBLE)
    return samples[loud[0] : loud[-1] + 1] if len(loud) else samples


def speak(scenario: Scenario, folder: Path) -> tuple[Scenario, dict[str, Path]]:
    """The scenario with the times of the spoken lines, and the audio of both sides."""
    other = VOICES[sum(map(ord, scenario.name)) % len(VOICES)]
    lines: list[Line] = []
    clips: list[tuple[Line, np.ndarray]] = []
    position = scenario.lines[0].start_ms
    for i, line in enumerate(scenario.lines):
        clip = _spoken(line.text, MY_VOICE if line.who == ME else other, folder)
        end = position + round(len(clip) * 1000 / SAMPLE_RATE)
        lines.append(replace(line, heard=line.text, start_ms=position, end_ms=end))
        clips.append((lines[-1], clip))
        if i + 1 < len(scenario.lines):
            position = end + scenario.lines[i + 1].start_ms - line.end_ms
    length = round((lines[-1].end_ms / 1000 + TAIL_S) * SAMPLE_RATE)
    audio = {who: np.zeros(length, np.float32) for who in (THEM, ME)}

    def add(who: str, clip: np.ndarray, at_ms: int) -> None:
        start = at_ms * SAMPLE_RATE // 1000
        audio[who][start : start + len(clip)] += clip

    for line, clip in clips:
        add(line.who, clip, line.start_ms)
        if scenario.loudspeakers and line.who == THEM:
            add(ME, clip * ECHO, line.start_ms + ECHO_DELAY_MS)
    paths = {}
    for who, samples in audio.items():
        paths[who] = folder / f"{who}.wav"
        soundfile.write(str(paths[who]), samples, SAMPLE_RATE, subtype="PCM_16")
    return replace(scenario, lines=tuple(lines)), paths


# The app -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Played:
    shown: list[Shown]  # without the words that nobody waits for
    report: dict[str, Any]  # the numbers that the app saves with the transcript
    log: str  # of the app: when its recognition fell behind, among other things
    session: Path | None


def app_config(folder: Path, suggest: str, models: dict[str, dict[str, Any]]) -> Config:
    """The configuration of the user with its data in `folder` and another model for the
    suggestions; the models are agreed to, because only invented text goes there."""
    config = load_config()
    raw = deepcopy(config.raw)
    raw["client"]["data_dir"] = str(folder / "data")
    raw["live"]["suggest"] = suggest
    raw["models"] |= models
    path = folder / "config.toml"
    path.write_text(render_toml(replace(config, raw=raw)), encoding="utf-8")
    config = load_config(path)
    for name in (config.live.suggest, config.live.translate):
        if recipient := create_model(config, name).recipient:
            consent.agree(config.data_dir, recipient)
    return config


def start(
    folder: Path, paths: dict[str, Path], notes: str
) -> tuple[subprocess.Popen[bytes], float]:
    """The app with both voices from files, and the moment when they began. `folder` holds the
    configuration of `app_config`; what the page is told goes to `page.log` there."""
    context = folder / "data" / "contexts" / NOTES
    context.mkdir(parents=True, exist_ok=True)
    (context / "notes.md").write_text(notes, encoding="utf-8")
    parts = setup(folder / "config.toml")
    assert isinstance(parts["brain"], list)
    recorder = [sys.executable, "-m", __name__, str(folder / "page.log")]
    settings = folder / "app.json"
    settings.write_text(json.dumps({**parts, "brain": [*recorder, *parts["brain"]]}))
    files = ["--sound-file", str(paths[THEM]), "--mic-file", str(paths[ME])]
    log = folder / "app.log"
    try:
        with log.open("wb") as out:
            app = subprocess.Popen(
                [*APP, "--setup", str(settings), "--start", NOTES, *files], stderr=out
            )
    except OSError as exc:
        raise VoiceError(f"cannot start the app, run native/app/build.sh: {exc}") from None
    limit = time.monotonic() + START_S
    while not (listening := _LISTENING.search(log.read_text(errors="replace"))):
        if app.poll() is not None or time.monotonic() > limit:
            stop(app)
            raise VoiceError(f"the app does not listen: {log.read_text(errors='replace')[-500:]}")
        time.sleep(0.1)
    return app, float(listening[1])


def stop(app: subprocess.Popen[bytes]) -> None:
    """As when its window is closed: it saves the transcript and ends its processes."""
    app.terminate()
    try:
        app.wait(STOP_S)
    except subprocess.TimeoutExpired:
        app.kill()
        app.wait()


def page_events(log: Path, origin: float) -> list[tuple[int, dict[str, Any]]]:
    """What the page was told, with the time in milliseconds of the scenario."""
    found = []
    for row in log.read_text(encoding="utf-8").splitlines():
        at, line = row.split(" ", 1)
        for event in json.loads(line).get("show", []):
            found.append((round((float(at) - origin) * 1000), event))
    return found


def suggestions(events: list[tuple[int, dict[str, Any]]]) -> list[Shown]:
    """What stood large on the page. Words that nobody waits for are left out, as in the replay
    of text, because the labels do not judge them."""
    seen: list[Shown] = []
    current: Shown | None = None
    for at, event in events:
        kind = event["k"]
        if kind == "meaning" and current:
            current.vi, current.reason = event["vi"], event["why"]
        if kind not in ("say", "past"):
            continue
        if current:
            current.until_ms, current = at, None
        if kind == "say" and event["kind"] not in (FOLLOW, "wait", "none"):
            current = Shown(at, event["en"], event["vi"], event["why"])
            seen.append(current)
    return seen


def replay(scenario: Scenario, paths: dict[str, Path], folder: Path) -> Played:
    """Raises VoiceError when the app ends early."""
    app, origin = start(folder, paths, scenario.notes)
    seconds = soundfile.info(str(paths[THEM])).duration
    try:
        app.wait(max(0.0, origin + seconds - time.time()))
        raise VoiceError("the app ended during the call")
    except subprocess.TimeoutExpired:
        pass
    finally:
        stop(app)
    [session] = (folder / "data" / "sessions").glob("*-*") or [None]
    report = json.loads((session / "metrics.json").read_text()) if session else {}
    events = page_events(folder / "page.log", origin)
    return Played(suggestions(events), report, (folder / "app.log").read_text(), session)


def _record(log: str, command: list[str]) -> int:
    """Runs the brain between the app and its page, and notes when each line passes."""
    brain = subprocess.Popen(command, stdout=subprocess.PIPE)
    assert brain.stdout
    with open(log, "ab", buffering=0) as file:
        for line in brain.stdout:
            file.write(f"{time.time():.3f} ".encode() + line)
            sys.stdout.buffer.write(line)
            sys.stdout.buffer.flush()
    return brain.wait()


if __name__ == "__main__":
    sys.exit(_record(sys.argv[1], sys.argv[2:]))
