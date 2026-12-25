"""The menu bar's controller without Qt: sessions started and stopped as the menu does."""

import threading
from pathlib import Path

import pytest
from support import copilot_config, silence, tone, write_config, write_wav

from live_interpreter.client.audio import AudioError, AudioSource
from live_interpreter.client.audio.file import FileSource
from live_interpreter.client.headless import ConsolePrinter
from live_interpreter.client.ui.app import AppController
from live_interpreter.client.ui.captions_model import CaptionsModel
from live_interpreter.config import Config, load_config


def controller(tmp_path: Path, audio: Path, opened: list[Path]) -> AppController:
    config_path = write_config(tmp_path)

    def sources(config: Config, status: object) -> list[AudioSource]:
        return [FileSource(audio)]  # real time, like capture

    return AppController(
        load_config(config_path),
        config_path,
        CaptionsModel(),
        lambda function: function(),  # no Qt thread here: run callbacks where they come
        sources,
        opened.append,
    )


def test_session_started_and_stopped_from_the_menu_is_listed_and_opens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LI_ENGINE_TOKEN", raising=False)
    audio = write_wav(tmp_path / "talk.wav", tone(3.2, amplitude=0.52) + silence(0.8) + tone(30))
    opened: list[Path] = []
    app = controller(tmp_path, audio, opened)
    captioned, left = threading.Event(), threading.Event()
    saved: list[Path | None] = []

    # a session hooks the model's on_shown for its metrics, so watch the view instead
    def on_change() -> None:
        if app.model.view():
            captioned.set()

    app.model.on_change = on_change
    app.on_saved = lambda markdown, error: saved.append(markdown)
    app.on_quit = left.set

    app.start()
    app.start()  # one session at a time
    assert app.running
    assert captioned.wait(30), "no caption was shown"
    assert app.status() == "live on local"
    app.quit()  # stops in order, keeps the transcript, then leaves
    assert left.wait(30)

    assert not app.running and app.status() == "not running"
    [markdown] = saved
    assert markdown is not None and markdown.is_file()
    assert app.last_transcript == markdown
    [recent] = app.recent()
    assert recent.directory == markdown.parent
    app.open_transcript(recent.directory)
    assert opened == [markdown.parent]


def test_the_recap_follows_the_transcript(tmp_path: Path) -> None:
    audio = write_wav(tmp_path / "talk.wav", tone(3.2, amplitude=0.52) + silence(0.8))
    app = controller(tmp_path, audio, [])
    app.config = load_config(copilot_config(tmp_path, "ok"))
    app.view = ConsolePrinter()
    app.copilot_on = True
    events: list[str] = []
    written = threading.Event()
    app.on_saved = lambda markdown, error: events.append("transcript")

    def on_recap(markdown: Path | None, error: str | None) -> None:
        events.append("recap")
        written.set()

    app.on_recap = on_recap
    app.start()
    assert written.wait(30)
    assert events == ["transcript", "recap"] and not app.recapping
    recap = app.last_recap()
    assert recap and "## Decisions\n\nNo decision was found." in recap.read_text()


def test_a_source_that_cannot_start_is_reported(tmp_path: Path) -> None:
    app = controller(tmp_path, tmp_path / "unused.wav", [])

    def no_capture(config: Config, status: object) -> list[AudioSource]:
        assert config.source == "app:com.example.player" and config.mic
        raise AudioError("system audio permission is denied")

    app.sources = no_capture
    app.set_source("app:com.example.player")
    app.set_mic(True)
    app.start()
    assert not app.running
    assert app.status() == "stopped: system audio permission is denied"


def test_a_copilot_in_the_cloud_needs_agreement_and_brings_the_microphone(tmp_path: Path) -> None:
    app = controller(tmp_path, tmp_path / "unused.wav", [])
    app.config = load_config(copilot_config(tmp_path, "ok", recipient="Example Provider"))
    asked: list[str] = []
    captured: list[bool] = []
    started: list[object] = []

    def answer(yes: bool) -> None:
        def confirm(text: str) -> bool:
            asked.append(text)
            return yes

        app.confirm = confirm

    def no_capture(config: Config, status: object) -> list[AudioSource]:
        captured.append(config.mic)
        raise AudioError("stop here")

    app.sources = no_capture
    app.view = ConsolePrinter()
    app.on_copilot = started.append
    answer(False)
    app.set_copilot(True)
    assert not app.copilot_on
    app.start()
    answer(True)
    app.set_copilot(True)
    assert app.copilot_on and "Example Provider" in asked[0]
    app.start()
    assert captured == [False, True]
    app.set_copilot(False)
    app.set_copilot(True)
    assert len(asked) == 2  # once per recipient
