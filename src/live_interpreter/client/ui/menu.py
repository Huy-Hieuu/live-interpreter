"""The menu bar item and `li app`: every action calls the AppController."""

from __future__ import annotations

import contextlib
import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QAction, QFont, QGuiApplication, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QMessageBox, QSystemTrayIcon

from live_interpreter.config import Config

from ..copilot import recap
from ..copilot.runner import Copilot
from . import hotkeys
from .app import AppController
from .captions_model import CaptionsModel
from .captions_window import (
    CaptionsWindow,
    Poster,
    application,
    captions_window,
    keep_above_everything,
    quit_on_interrupt,
    run_as_accessory,
)
from .copilot_window import CopilotScreen


def _icon() -> QIcon:
    """A small "Li" drawn as a mask, so macOS tints it for light and dark menu bars."""
    pixmap = QPixmap(44, 44)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    font = QFont()
    font.setBold(True)
    font.setPixelSize(30)
    painter.setFont(font)
    painter.drawText(QRectF(pixmap.rect()), Qt.AlignmentFlag.AlignCenter, "Li")
    painter.end()
    icon = QIcon(pixmap)
    icon.setIsMask(True)
    return icon


class AppMenu:
    """The menu bar item. The menu is rebuilt from the controller whenever it opens or the
    controller changes; the caption window shows while a session runs."""

    def __init__(
        self,
        controller: AppController,
        window: CaptionsWindow | None,
        screen: CopilotScreen | None = None,
    ) -> None:
        self.controller = controller
        self.window = window
        self.screen = screen
        self.menu = QMenu()
        self.menu.aboutToShow.connect(self.rebuild)
        self.sources = QMenu("Source")
        self.sources.aboutToShow.connect(self._fill_sources)
        self.notes = QMenu("Notes for the copilot")
        self.recent = QMenu("Recent sessions")
        self.tray = QSystemTrayIcon(_icon())
        self.tray.setToolTip("live-interpreter")
        self.tray.setContextMenu(self.menu)
        self.tray.messageClicked.connect(lambda: self._open_offered())
        controller.on_change = self.changed
        controller.on_saved = self.saved
        controller.on_recap = self.recap_written
        self._open_offered: Callable[[], None] = self._open_last
        self.rebuild()

    def changed(self) -> None:
        if self.window is not None:
            if self.controller.running and not self.window.isVisible():
                self.window.show()
                keep_above_everything(self.window)  # showing again resets the level
            elif not self.controller.running and self.window.isVisible():
                self.window.hide()
        self.tray.setToolTip(f"live-interpreter: {self.controller.status()}")
        self.rebuild()

    def saved(self, markdown: Path | None, error: str | None) -> None:
        """Stopping offers the transcript: a notification that opens it, and the menu."""
        self._open_offered = self._open_last
        if markdown is not None:
            self.tray.showMessage("Transcript saved", str(markdown))
        elif error:
            self.tray.showMessage("Session stopped", error, QSystemTrayIcon.MessageIcon.Warning)

    def recap_written(self, markdown: Path | None, error: str | None) -> None:
        if markdown is not None:
            self._open_offered = lambda: self.controller.open_recap(markdown)
            self.tray.showMessage("Recap ready", "Click to read what is left to do.")
        elif error:
            self.tray.showMessage("Recap", error, QSystemTrayIcon.MessageIcon.Warning)

    def _open_last(self) -> None:
        if self.controller.last_transcript is not None:
            self.controller.open_transcript(self.controller.last_transcript.parent)

    def _copy_draft(self, directory: Path) -> None:
        with contextlib.suppress(OSError):  # deleted since the menu was opened
            QGuiApplication.clipboard().setText(recap.message(directory))

    def _check(self, menu: QMenu, text: str, checked: bool, slot: Callable[..., object]) -> QAction:
        action = menu.addAction(text)
        action.setCheckable(True)
        action.setChecked(checked)
        action.triggered.connect(slot)
        return action

    def rebuild(self) -> None:
        c = self.controller
        menu = self.menu
        menu.clear()
        menu.addAction(f"Status: {c.status()}").setEnabled(False)
        if c.running:
            menu.addAction("Stop session", c.stop)
        else:
            menu.addAction("Start session", c.start)
        menu.addSeparator()

        menu.addMenu(self.sources)
        self._fill_sources(with_apps=False)
        microphone = self._check(menu, "Microphone", c.mic or c.copilot_on, c.set_mic)
        microphone.setEnabled(not c.copilot_on)  # the copilot has to hear when he answers
        self._check(menu, "Show original", c.show_original, c.set_show_original)
        menu.addSeparator()

        self._check(menu, "Meeting copilot", c.copilot_on, c.set_copilot)
        menu.addMenu(self.notes)
        self._fill_notes()
        if c.copilot and self.screen:
            for text, name, action in self.screen.actions():
                keys = c.config.hotkeys[name]
                menu.addAction(f"{text}\t{hotkeys.label(keys)}" if keys else text, action)
        menu.addSeparator()

        if c.last_transcript is not None:
            menu.addAction("Open last transcript", self._open_last)
            if c.recapping:
                menu.addAction("Writing the recap...").setEnabled(False)
            elif markdown := c.last_recap():
                menu.addAction("Open last recap", lambda: c.open_recap(markdown))
                menu.addAction("Copy draft message", lambda: self._copy_draft(markdown.parent))
            elif c.copilot_on:
                menu.addAction("Write recap of last session", c.write_recap)
        self.recent.clear()
        for session in c.recent():
            label = f"{session.started_at:%d %b %H:%M}  {session.title}"
            self.recent.addAction(label, lambda *_, d=session.directory: c.open_transcript(d))
        self.recent.setEnabled(not self.recent.isEmpty())
        menu.addMenu(self.recent)
        menu.addSeparator()
        menu.addAction("Quit", c.quit)

    def _fill_notes(self) -> None:
        c = self.controller
        menu = self.notes
        menu.clear()
        self._check(menu, "None", not c.notes, lambda *_: c.set_notes(""))
        for name in c.note_folders():
            self._check(menu, name, c.notes == name, lambda *_, n=name: c.set_notes(n))
        menu.addSeparator()
        menu.addAction("Open the folder with all notes", c.open_notes)

    def _fill_sources(self, with_apps: bool = True) -> None:
        """System audio, then the running applications (asked when the submenu opens)."""
        c = self.controller
        menu = self.sources
        menu.clear()
        self._check(menu, "System audio", c.source == "system", lambda *_: c.set_source("system"))
        apps = c.running_apps() if with_apps else []
        if c.source != "system" and not any(f"app:{b}" == c.source for b, _ in apps):
            self._check(menu, c.source.removeprefix("app:"), True, lambda *_: None)
        if apps:
            menu.addSeparator()
        for bundle, name in apps:
            source = f"app:{bundle}"
            self._check(menu, name, c.source == source, lambda *_, s=source: c.set_source(s))


def _agree(text: str) -> bool:
    """Asks once per recipient before any text of a call leaves this Mac."""
    box = QMessageBox(QMessageBox.Icon.Question, "Meeting copilot", "Use the meeting copilot?")
    box.setInformativeText(text)
    yes = box.addButton("I agree", QMessageBox.ButtonRole.AcceptRole)
    box.setDefaultButton(box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole))
    box.raise_()
    box.activateWindow()
    box.exec()
    return box.clickedButton() is yes


def run_app(config: Config, config_path: Path | None) -> int:
    """`li app`: the menu bar item; the caption window shows while a session runs."""
    app = application()
    app.setQuitOnLastWindowClosed(False)
    run_as_accessory()
    poster = Poster()
    model = CaptionsModel(config.caption_lines, config.show_original, config.show_mic)
    window = captions_window(config, model)
    window.hide()
    controller = AppController(config, config_path, model, poster.post)
    controller.show_original = window.settings.show_original
    controller.on_show_original = window.set_show_original
    screen = CopilotScreen(model, poster.post)
    controller.view = screen.view
    controller.confirm = _agree

    def on_copilot(copilot: Copilot | None) -> None:
        if copilot:
            screen.start(copilot, window, config.hotkeys)
        else:
            screen.stop()

    controller.on_copilot = on_copilot
    menu = AppMenu(controller, window, screen)
    controller.on_quit = app.quit
    menu.tray.show()
    quit_on_interrupt(app, controller.quit)
    print("li: running in the menu bar; quit from its menu or with Ctrl+C", file=sys.stderr)
    app.exec()
    window.close()
    return 0
