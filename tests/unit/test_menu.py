"""The menu bar item, offscreen: each menu action calls the controller."""

from datetime import datetime
from pathlib import Path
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
        self.last_transcript: Path | None = Path("/sessions/1/transcript.md")
        self.on_change: Any = None
        self.on_saved: Any = None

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

    def set_show_original(self, on: bool) -> None:
        self.calls.append(("set_show_original", (on,)))

    def set_source(self, source: str) -> None:
        self.calls.append(("set_source", (source,)))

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
