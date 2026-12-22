"""The caption window: frameless, translucent, always on top, never takes focus.

It only paints the caption view model. On macOS a few Objective-C calls keep it above
full-screen applications and on every desktop space.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import html
import signal
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal, Slot
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizeGrip,
    QVBoxLayout,
    QWidget,
)

from live_interpreter.config import Config

from ..audio import AudioError
from ..headless import ConsolePrinter
from ..session import Session, recover_sessions, session_sources
from .app import PostingSink, SessionThread
from .captions_model import SETTINGS_FILE, CaptionLine, CaptionSettings, CaptionsModel

DEFAULT_SIZE = (720, 170)
MIN_FONT, MAX_FONT = 12, 64
SAVE_DELAY_MS = 500
NOT_TRANSLATED = "not translated"

# AppKit values: NSStatusWindowLevel; join all spaces, stay put, show over full-screen apps.
_STATUS_WINDOW_LEVEL = 25
_ALL_SPACES, _STATIONARY, _IGNORES_CYCLE, _FULL_SCREEN_AUXILIARY = 1, 1 << 4, 1 << 6, 1 << 8
_ACCESSORY_POLICY = 1  # no Dock icon; the app lives in the menu bar


class Poster(QObject):
    """Runs functions on the Qt thread; `post` may be called from any thread."""

    _call = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self._call.connect(self._run)  # queued when emitted from another thread

    def post(self, function: Callable[[], None]) -> None:
        self._call.emit(function)

    @Slot(object)
    def _run(self, function: Callable[[], None]) -> None:
        function()


class _ObjC:
    """The few Objective-C messages the window needs, sent through libobjc."""

    def __init__(self) -> None:
        lib = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc") or "libobjc.dylib")
        for name in ("sel_registerName", "objc_getClass"):
            getattr(lib, name).restype = ctypes.c_void_p
            getattr(lib, name).argtypes = [ctypes.c_char_p]
        self.lib = lib
        send = ctypes.cast(lib.objc_msgSend, ctypes.c_void_p).value or 0
        # arm64 needs the exact prototype of each call, so one function type per shape
        void_p = ctypes.c_void_p
        self.get = ctypes.CFUNCTYPE(void_p, void_p, void_p)(send)
        self.set_long = ctypes.CFUNCTYPE(None, void_p, void_p, ctypes.c_long)(send)
        self.set_ulong = ctypes.CFUNCTYPE(None, void_p, void_p, ctypes.c_ulong)(send)
        self.set_bool = ctypes.CFUNCTYPE(None, void_p, void_p, ctypes.c_bool)(send)

    def sel(self, name: str) -> int:
        return self.lib.sel_registerName(name.encode())

    def cls(self, name: str) -> int:
        return self.lib.objc_getClass(name.encode())


def _is_cocoa() -> bool:
    return sys.platform == "darwin" and QApplication.platformName() == "cocoa"


def run_as_accessory() -> None:
    """No Dock icon and no menu of our own: the app never takes the place of the one in use."""
    if _is_cocoa():
        objc = _ObjC()
        app = objc.get(objc.cls("NSApplication"), objc.sel("sharedApplication"))
        objc.set_long(app, objc.sel("setActivationPolicy:"), _ACCESSORY_POLICY)


def keep_above_everything(widget: QWidget) -> None:
    """Above full-screen applications and on every desktop space (macOS only)."""
    if not _is_cocoa():
        return  # other platforms only get Qt's always-on-top hint
    objc = _ObjC()
    window = objc.get(int(widget.winId()), objc.sel("window"))
    if not window:
        return
    behavior = _ALL_SPACES | _STATIONARY | _IGNORES_CYCLE | _FULL_SCREEN_AUXILIARY
    objc.set_long(window, objc.sel("setLevel:"), _STATUS_WINDOW_LEVEL)
    objc.set_ulong(window, objc.sel("setCollectionBehavior:"), behavior)
    objc.set_bool(window, objc.sel("setHidesOnDeactivate:"), False)


def caption_html(lines: list[CaptionLine], font_size: int) -> str:
    """The captions as rich text: Vietnamese large, the English original small and grey,
    partial text in italics with its unstable end dimmed."""
    small = max(MIN_FONT, round(font_size * 0.6))
    parts = []
    for line in lines:
        if line.partial:
            stable, rest = (
                html.escape(line.text[: line.stable]),
                html.escape(line.text[line.stable :]),
            )
            parts.append(
                f'<p style="font-size:{small}px; font-style:italic; color:#d0d0d0">'
                f'{stable}<span style="color:#8a8a8a">{rest}</span></p>'
            )
            continue
        original = (
            f'<span style="font-size:{small}px; color:#a8a8a8">{html.escape(line.original)}'
            "</span><br>"
            if line.original
            else ""
        )
        if line.untranslated:
            text = (
                f"{html.escape(line.text)} "
                f'<span style="font-size:{small}px; color:#f2b84b">({NOT_TRANSLATED})</span>'
            )
        else:
            text = html.escape(line.text)
        parts.append(f'<p style="font-size:{font_size}px; color:#ffffff">{original}{text}</p>')
    return "".join(parts)


@dataclass(frozen=True)
class Row:
    """One row of caption text that is wholly on screen."""

    seg: int
    start: int  # of the row's text in its caption
    text: str
    top: int  # pixels from the top of the window


class CaptionsWindow(QWidget):
    """Paints the view model; dragged to move, resized from the corner, adjusted from its
    context menu. Its appearance is saved to `settings_path` whenever it changes."""

    def __init__(self, model: CaptionsModel, settings: CaptionSettings, settings_path: Path):
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.model = model
        self.settings = settings
        self.settings_path = settings_path
        self.setWindowTitle("live-interpreter captions")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.captions = QLabel()
        self.captions.setTextFormat(Qt.TextFormat.RichText)
        self.captions.setWordWrap(True)
        self.captions.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.status = QLabel()
        self.status.setStyleSheet("color: #9a9a9a; font-size: 11px")
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(QSizeGrip(self), 0, Qt.AlignmentFlag.AlignBottom)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 6, 4)
        layout.addWidget(self.captions, 1)
        layout.addLayout(bottom)

        self._drag: QPoint | None = None
        self._save_timer = QTimer(self, singleShot=True, interval=SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self.save_settings)
        if settings.geometry:
            self.setGeometry(*settings.geometry)
        else:  # centred near the bottom of the main screen, where subtitles are
            self.resize(*DEFAULT_SIZE)
            if screen := QApplication.primaryScreen():
                area = screen.availableGeometry()
                x = area.center().x() - DEFAULT_SIZE[0] // 2
                self.move(x, area.bottom() - DEFAULT_SIZE[1] - 60)
        model.show_original = settings.show_original
        model.on_change = self.refresh
        self.refresh()

    # Content -------------------------------------------------------------------------------

    def refresh(self) -> None:
        self.captions.setText(caption_html(self.model.view(), self.settings.font_size))
        status = self.model.status.describe()
        self.status.setText(f"{status} · {self.model.message}" if self.model.message else status)

    def rows(self) -> list[Row]:
        """The caption rows a viewer can read now, laid out as the label lays them out."""
        lines = self.model.view()
        document = QTextDocument()
        document.setDocumentMargin(0)
        document.setDefaultFont(self.captions.font())
        document.setHtml(self.captions.text())
        document.setTextWidth(self.captions.width())
        rows = []
        block = document.begin()
        for line in lines:
            origin = document.documentLayout().blockBoundingRect(block).top()
            layout = block.layout()
            for index in range(layout.lineCount()):
                row = layout.lineAt(index)
                top = origin + row.y()
                if top + row.height() <= self.captions.height():
                    start = row.textStart()
                    text = block.text()[start : start + row.textLength()]
                    rows.append(Row(line.seg, start, text, self.captions.y() + round(top)))
            block = block.next()
        return rows

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, round(255 * self.settings.opacity)))
        painter.drawRoundedRect(self.rect(), 12, 12)

    # Appearance ----------------------------------------------------------------------------

    def set_font_size(self, size: int) -> None:
        self.settings.font_size = max(MIN_FONT, min(MAX_FONT, size))
        self.refresh()
        self._changed()

    def set_opacity(self, opacity: float) -> None:
        self.settings.opacity = round(max(0.2, min(1.0, opacity)), 2)
        self.update()
        self._changed()

    def set_show_original(self, on: bool) -> None:
        self.settings.show_original = on
        self.model.set_show_original(on)
        self._changed()

    def _changed(self) -> None:
        self._save_timer.start()

    def save_settings(self) -> None:
        geometry = self.geometry()
        self.settings.geometry = [geometry.x(), geometry.y(), geometry.width(), geometry.height()]
        self.settings.save(self.settings_path)

    def moveEvent(self, event: object) -> None:
        self._changed()

    def resizeEvent(self, event: object) -> None:
        self._changed()

    def closeEvent(self, event: object) -> None:
        self.save_settings()

    # Mouse ---------------------------------------------------------------------------------

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag is not None:
            self.move(event.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag = None

    def context_menu(self) -> QMenu:
        menu = QMenu(self)
        font = self.settings.font_size
        menu.addAction("Larger text", lambda: self.set_font_size(font + 2))
        menu.addAction("Smaller text", lambda: self.set_font_size(font - 2))
        opacity = self.settings.opacity
        menu.addAction("More opaque", lambda: self.set_opacity(opacity + 0.1))
        menu.addAction("More transparent", lambda: self.set_opacity(opacity - 0.1))
        original = menu.addAction("Show original")
        original.setCheckable(True)
        original.setChecked(self.settings.show_original)
        original.toggled.connect(self.set_show_original)
        return menu

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        self.context_menu().exec(event.globalPos())


def captions_window(config: Config, model: CaptionsModel) -> CaptionsWindow:
    """The caption window with the settings remembered in the data directory."""
    path = config.data_dir / SETTINGS_FILE
    window = CaptionsWindow(model, CaptionSettings.load(path, config.show_original), path)
    window.show()
    keep_above_everything(window)
    return window


def every(app: QApplication, ms: int, call: Callable[[], None]) -> QTimer:
    """Calls `call` on the Qt thread every `ms` until the timer is stopped."""
    timer = QTimer(app, interval=ms)
    timer.timeout.connect(call)
    timer.start()
    return timer


def quit_on_interrupt(app: QApplication, stop: Callable[[], None]) -> QTimer:
    """Ctrl+C in the terminal calls `stop`. Qt holds the main thread, so a timer gives
    Python a moment to run its signal handler."""
    signal.signal(signal.SIGINT, lambda *_: stop())
    signal.signal(signal.SIGTERM, lambda *_: stop())
    return every(app, 200, lambda: None)


def application() -> QApplication:
    app = QApplication.instance() or QApplication([])
    assert isinstance(app, QApplication)
    return app


def show_session(
    config: Config, model: CaptionsModel, session: Session, poster: Poster
) -> tuple[Path | None, str | None]:
    """Run `session` with its captions in the window until its sources end or Ctrl+C: the
    Markdown transcript, and the error that ended the session, if any. The session's sinks
    feed `model` through `poster`, both made after `application()`."""
    app = application()
    window = captions_window(config, model)
    result: dict[str, Path | str | None] = {}

    def done(markdown: Path | None, error: str | None) -> None:
        result.update(markdown=markdown, error=error)
        poster.post(app.quit)

    thread = SessionThread(session, done)
    quit_on_interrupt(app, thread.stop)
    thread.start()
    app.exec()
    thread.join()
    window.close()
    markdown, error = result["markdown"], result["error"]
    assert not isinstance(markdown, str) and not isinstance(error, Path)
    return markdown, error


def run_window_session(
    config: Config, config_path: Path | None, file: Path | None, fast: bool, title: str | None
) -> int:
    """`li start`: one session with the caption window; ends with the source or Ctrl+C."""
    application()
    printer = ConsolePrinter(events=False)  # statuses and the transcript location
    poster = Poster()
    model = CaptionsModel(config.caption_lines, config.show_original, config.show_mic)
    try:
        sources = session_sources(
            config, file, fast, lambda text: poster.post(lambda: model.on_status(text))
        )
    except AudioError as exc:
        print(f"li: {exc}", file=sys.stderr)
        return 2
    recover_sessions(config, printer.on_status)
    run_as_accessory()
    sinks = [printer, PostingSink(model, poster.post)]
    session = Session(config, config_path, sources, sinks, title, fast)
    model.on_shown = session.metrics.shown
    markdown, error = show_session(config, model, session, poster)
    printer.saved(markdown)
    return 1 if error else 0
