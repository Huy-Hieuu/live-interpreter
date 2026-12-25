"""The menu bar item, offscreen: each menu action calls the controller."""

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QAction  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from live_interpreter.client.ui.app import RecentSession  # noqa: E402
from live_interpreter.client.ui.menu import AppMenu  # noqa: E402


class FakeController:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.running = False
        self.source = "system"
        self.mic = False
        self.show_original = False
        self.copilot_on = False
        self.notes = ""
        self.copilot: Any = None
        self.config = SimpleNamespace(hotkeys={"help": "ctrl+option+h"})
        self.last_transcript: Path | None = Path("/sessions/1/transcript.md")
        self.on_change: Any = None
        self.on_saved: Any = None
        self.on_recap: Any = None
        self.recapping: Path | None = None
        self.recap: Path | None = None

    def status(self) -> str:
        return "live on gpu (fallback)" if self.running else "not running"

    def recent(self) -> list[RecentSession]:
        started = datetime(2026, 5, 4, 9, 30).astimezone()
        return [RecentSession("Weekly sync", started, Path("/sessions/1"))]

    def running_apps(self) -> list[tuple[str, str]]:
        return [("com.example.meet", "Meet"), ("com.example.player", "Player")]

    def start(self) -> None:
        self.calls.append(("start", ()))

    def stop(self) -> None:
        self.calls.append(("stop", ()))

    def quit(self) -> None:
        self.calls.append(("quit", ()))

    def set_mic(self, on: bool) -> None:
        self.calls.append(("set_mic", (on,)))

    def set_copilot(self, on: bool) -> None:
        self.calls.append(("set_copilot", (on,)))

    def note_folders(self) -> list[str]:
        return ["shop"]

    def set_notes(self, name: str) -> None:
        self.calls.append(("set_notes", (name,)))

    def open_notes(self) -> None:
        self.calls.append(("open_notes", ()))

    def set_show_original(self, on: bool) -> None:
        self.calls.append(("set_show_original", (on,)))

    def set_source(self, source: str) -> None:
        self.calls.append(("set_source", (source,)))

    def last_recap(self) -> Path | None:
        return self.recap

    def write_recap(self) -> None:
        self.calls.append(("write_recap", ()))

    def open_recap(self, markdown: Path) -> None:
        self.calls.append(("open_recap", (markdown,)))

    def open_transcript(self, directory: Path) -> None:
        self.calls.append(("open_transcript", (directory,)))


@pytest.fixture(scope="module")
def app() -> QApplication:
    existing = QApplication.instance()
    return existing if isinstance(existing, QApplication) else QApplication([])


def actions(menu: QMenu) -> dict[str, QAction]:
    return {action.text(): action for action in menu.actions() if action.text()}


def test_each_menu_action_calls_the_controller(app: QApplication) -> None:
    fake = FakeController()
    menu = AppMenu(fake, None)  # type: ignore[arg-type]
    items = actions(menu.menu)
    assert not items["Status: not running"].isEnabled()

    items["Start session"].trigger()
    items["Microphone"].trigger()
    items["Show original"].trigger()
    items["Open last transcript"].trigger()
    actions(menu.recent)["04 May 09:30  Weekly sync"].trigger()
    menu._fill_sources()  # as when the submenu opens
    sources = actions(menu.sources)
    assert sources["System audio"].isChecked()
    sources["Player"].trigger()
    items["Quit"].trigger()
    assert fake.calls == [
        ("start", ()),
        ("set_mic", (True,)),
        ("set_show_original", (True,)),
        ("open_transcript", (Path("/sessions/1"),)),
        ("open_transcript", (Path("/sessions/1"),)),
        ("set_source", ("app:com.example.player",)),
        ("quit", ()),
    ]

    fake.running = True
    fake.calls.clear()
    menu.changed()
    items = actions(menu.menu)
    assert "Status: live on gpu (fallback)" in items
    items["Stop session"].trigger()
    assert fake.calls == [("stop", ())]
    assert menu.tray.toolTip() == "live-interpreter: live on gpu (fallback)"


class FakeScreen:
    def __init__(self) -> None:
        self.pressed: list[str] = []

    def actions(self) -> list[tuple[str, str, Any]]:
        return [("Help me now", "help", lambda: self.pressed.append("help"))]


def test_the_copilot_is_chosen_in_the_menu_and_can_be_asked_there(app: QApplication) -> None:
    fake, screen = FakeController(), FakeScreen()
    menu = AppMenu(fake, None, screen)  # type: ignore[arg-type]
    items = actions(menu.menu)
    assert not items["Meeting copilot"].isChecked()
    assert not any("Help me now" in text for text in items)
    items["Meeting copilot"].trigger()
    folders = actions(menu.notes)
    assert folders["None"].isChecked()
    folders["shop"].trigger()
    folders["Open the folder with all notes"].trigger()
    assert fake.calls == [("set_copilot", (True,)), ("set_notes", ("shop",)), ("open_notes", ())]

    fake.copilot_on, fake.notes, fake.copilot, fake.running = True, "shop", object(), True
    menu.changed()
    items = actions(menu.menu)
    microphone = items["Microphone"]
    assert microphone.isChecked() and not microphone.isEnabled()
    assert actions(menu.notes)["shop"].isChecked()
    items["Help me now\t\u2303\u2325H"].trigger()
    assert screen.pressed == ["help"]


def test_the_recap_is_written_opened_and_its_message_copied(
    app: QApplication, tmp_path: Path
) -> None:
    fake = FakeController()
    menu = AppMenu(fake, None)  # type: ignore[arg-type]
    assert "Write recap of last session" not in actions(menu.menu)  # the copilot is off
    fake.copilot_on = True
    menu.rebuild()
    actions(menu.menu)["Write recap of last session"].trigger()
    fake.recapping = tmp_path
    menu.rebuild()
    assert not actions(menu.menu)["Writing the recap..."].isEnabled()

    fake.recapping, fake.recap = None, tmp_path / "recap.md"
    (tmp_path / "recap.json").write_text('{"message": "Hi Ruth, thank you."}')
    menu.recap_written(fake.recap, None)
    menu.tray.messageClicked.emit()  # the notification opens it
    menu.rebuild()
    actions(menu.menu)["Open last recap"].trigger()
    actions(menu.menu)["Copy draft message"].trigger()
    assert QApplication.clipboard().text() == "Hi Ruth, thank you."
    opened = ("open_recap", (fake.recap,))
    assert fake.calls == [("write_recap", ()), opened, opened]
