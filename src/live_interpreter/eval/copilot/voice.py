"""Plays a scenario as speech, one audio file for each side, in real time through the complete
client: engine, copilot and the copilot's panel. No sound is played."""

from __future__ import annotations

import os
import re
import subprocess
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import soundfile

from live_interpreter.client.audio.file import FileSource
from live_interpreter.client.session import Session
from live_interpreter.config import Config
from live_interpreter.protocol import SAMPLE_RATE

from .replay import TAIL_S, Shown
from .scenario import ME, THEM, Line, Scenario
from .simulate import ECHO_DELAY_MS

SAMPLE_MS = 20  # how often the panel is read
# Voices that come with macOS. He has an accent, and the other side is a different person in
# each scenario.
MY_VOICE = "Aman"
VOICES = ("Samantha", "Daniel", "Karen", "Moira", "Tessa")
ECHO = 0.3  # of the loudspeakers in the microphone
AUDIBLE = 0.01
NOTES = "scenario"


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


def replay(
    scenario: Scenario, paths: dict[str, Path], config: Config, config_path: Path | None
) -> tuple[list[Shown], Session]:
    """What the panel showed, and the session. `config` names the model; the session goes to
    its data directory. Raises VoiceError when the session ends early."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # before Qt starts
    from live_interpreter.client.copilot.runner import Copilot
    from live_interpreter.client.ui.app import PostingSink
    from live_interpreter.client.ui.captions_model import CaptionsModel
    from live_interpreter.client.ui.captions_window import (
        CaptionsWindow,
        Poster,
        application,
        every,
        show_session,
    )
    from live_interpreter.client.ui.copilot_window import CopilotScreen

    folder = config.data_dir / "contexts" / NOTES
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "notes.md").write_text(scenario.notes, encoding="utf-8")
    config = replace(
        config,
        mic=True,
        hotkeys=dict.fromkeys(config.hotkeys, ""),  # they belong to the user meanwhile
        copilot=replace(config.copilot, enabled=True, notes=NOTES),
    )
    app = application()
    poster = Poster()
    model = CaptionsModel(config.caption_lines)
    screen = CopilotScreen(model, poster.post)
    copilot = Copilot(config, screen.view)
    sources = [FileSource(paths[THEM], name="system"), FileSource(paths[ME], name="mic")]
    session = Session(
        config,
        config_path,
        sources,
        [PostingSink(model, poster.post)],
        scenario.name,
        copilot=copilot,
    )
    started: list[float] = []  # when position 0 of the audio was "played"
    seen: list[Shown] = []

    def audio(source: str, end_ms: int) -> None:
        session.metrics.audio(source, end_ms)
        if not started:
            started.append(time.monotonic() - end_ms / 1000)

    session.controller.on_audio = audio

    def sample() -> None:
        panel = screen.panel
        now = round((time.monotonic() - started[0]) * 1000) if started else 0
        text = panel.english.text() if panel and panel.isVisible() else ""
        current = seen[-1] if seen and seen[-1].until_ms is None else None
        if current and current.say != text:
            current.until_ms = now
            current = None
        if text and not current:
            seen.append(Shown(now, text, "", ""))
        elif current and panel:
            current.vi = re.sub("<[^>]+>", " ", panel.meaning.text())

    def on_window(window: CaptionsWindow) -> None:
        screen.start(copilot, window, config.hotkeys)

    timer = every(app, SAMPLE_MS, sample)
    _, error = show_session(config, model, session, poster, on_window)
    timer.stop()
    screen.stop()
    if error:
        raise VoiceError(error)
    return seen, session
