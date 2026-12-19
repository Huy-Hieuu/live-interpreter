"""The menu bar's controller without Qt: sessions started and stopped as the menu does."""

import threading
from pathlib import Path

import pytest
from support import silence, tone, write_config, write_wav

from live_interpreter.client.audio import AudioError, AudioSource
from live_interpreter.client.audio.file import FileSource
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
