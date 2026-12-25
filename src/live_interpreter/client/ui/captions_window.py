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
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QObject,
    QPoint,
    QPointF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QTextDocument,
    QTextLine,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizeGrip,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from live_interpreter.config import Config

from ..audio import AudioError
from ..audio.mic import MicState
from ..copilot.runner import open_copilot
from ..headless import ConsolePrinter
from ..session import Session, recover_sessions, session_sources
from .app import PostingSink, SessionThread
from .captions_model import SETTINGS_FILE, CaptionLine, CaptionSettings, CaptionsModel

DEFAULT_SIZE = (720, 170)
MIN_SIZE = (240, 80)
MIN_FONT, MAX_FONT = 12, 64
CAPTION_GAP = 8  # pixels between captions
SCROLL_MS = 250
FADED_CUT = 0.1  # share of a row beyond the top edge at which it is gone
SAVE_DELAY_MS = 500
NOT_TRANSLATED = "not translated"

# AppKit values: NSStatusWindowLevel; join all spaces, stay put, show over full-screen apps.
_STATUS_WINDOW_LEVEL = 25
_ALL_SPACES, _STATIONARY, _IGNORES_CYCLE, _FULL_SCREEN_AUXILIARY = 1, 1 << 4, 1 << 6, 1 << 8
_NONACTIVATING_PANEL = 1 << 7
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


def keep_above_everything(widget: QWidget, take_keys: bool = False) -> None:
    """Above full-screen applications and on every desktop space (macOS only). With `take_keys`
    it receives the keyboard while the application in front stays in front."""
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
    if take_keys:
        style = objc.get(window, objc.sel("styleMask")) or 0
        objc.set_ulong(window, objc.sel("setStyleMask:"), style | _NONACTIVATING_PANEL)
        objc.get(window, objc.sel("makeKeyWindow"))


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
                f'<p style="margin:0 0 {CAPTION_GAP}px 0; font-size:{small}px; '
                f'font-style:italic; color:#d0d0d0">'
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
        parts.append(
            f'<p style="margin:0 0 {CAPTION_GAP}px 0; font-size:{font_size}px; color:#ffffff">'
            f"{original}{text}</p>"
        )
    return "".join(parts)


@dataclass(frozen=True)
class Row:
    """One row of caption text that is wholly on screen."""

    seg: int
    start: int  # of the row's text in its caption
    text: str
    top: int  # pixels from the top of the window


class CaptionText(QWidget):
    """The captions as one text that keeps its newest row in view. Text on screen stays where
    it is while the newest caption fits below it; otherwise all of it glides up."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[CaptionLine] = []
        self.document = QTextDocument(self)
        self.document.setDocumentMargin(0)
        self.offset = 0.0  # of the widget's top edge in the text
        self._scroll = QVariantAnimation(self, duration=SCROLL_MS)
        self._scroll.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self._scroll.valueChanged.connect(self._scroll_to)

    def show_lines(self, lines: list[CaptionLine], font_size: int) -> None:
        before = self._tops()
        self.lines = lines
        self.document.setDefaultFont(self.font())
        self.document.setHtml(caption_html(lines, font_size))
        self.document.setTextWidth(self.width())
        after = self._tops()
        kept = next((seg for seg in after if seg in before), None)
        # Captions dropped at the top move the text; the offset follows, so nothing is seen.
        start = 0.0 if kept is None else self.offset + after[kept] - before[kept]
        end = max(start, self._lowest_offset())
        if (
            self._scroll.state() == QVariantAnimation.State.Running
            and start == self.offset
            and end == self._scroll.endValue()
        ):
            return self.update()  # already gliding there, as when the newest caption grows
        self._scroll.stop()
        self._scroll_to(start)
        if end > start:
            self._scroll.setStartValue(start)
            self._scroll.setEndValue(end)
            self._scroll.start()

    def _lowest_offset(self) -> float:
        """The offset that puts the end of the text at the lower edge, or the top of the last
        row at the upper edge when the row is taller than the window."""
        layout = self.document.lastBlock().layout()
        top = layout.position().y()
        last = layout.lineAt(layout.lineCount() - 1).y() if layout.lineCount() else 0.0
        return top + min(layout.boundingRect().height() - self.height(), last)

    def _scroll_to(self, offset: float) -> None:
        self.offset = offset
        self.update()

    def _tops(self) -> dict[int, float]:
        """Where each caption starts in the text, by segment."""
        layout = self.document.documentLayout()
        return {
            line.seg: layout.blockBoundingRect(self.document.findBlockByNumber(i)).top()
            for i, line in enumerate(self.lines)
        }

    def _text_rows(self) -> Iterator[tuple[CaptionLine, QTextLine, str, QPointF]]:
        """Each row with its text and the place of its paragraph in the widget."""
        layout = self.document.documentLayout()
        for i, line in enumerate(self.lines):
            block = self.document.findBlockByNumber(i)
            origin = layout.blockBoundingRect(block).topLeft() - QPointF(0, self.offset)
            for index in range(block.layout().lineCount()):
                row = block.layout().lineAt(index)
                start = row.textStart()
                yield line, row, block.text()[start : start + row.textLength()], origin

    def rows(self) -> list[Row]:
        """The rows a viewer can read now."""
        return [
            Row(line.seg, row.textStart(), text, self.y() + round(origin.y() + row.y()))
            for line, row, text, origin in self._text_rows()
            if origin.y() + row.y() > -1  # rounding of the layout
            and origin.y() + row.y() + row.height() < self.height() + 1
        ]

    def resizeEvent(self, event: object) -> None:
        self._scroll.stop()
        self.document.setTextWidth(self.width())
        self._scroll_to(max(0.0, self._lowest_offset()))

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        for _, row, _, origin in self._text_rows():
            # A row that leaves at the top fades out, so no half letters stay on screen.
            cut = -(origin.y() + row.y()) / row.height()
            if cut < FADED_CUT:
                painter.setOpacity(min(1.0, 1 - cut / FADED_CUT))
                row.draw(painter, origin)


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

        self.captions = CaptionText()
        self.status = QLabel()
        self.status.setStyleSheet("color: #9a9a9a; font-size: 11px")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.warning = QLabel()  # in a small window, the status is cut off and this is not
        self.warning.setStyleSheet("color: #ffb84d; font-size: 11px; font-weight: 600")
        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        bottom.addWidget(self.warning)
        bottom.addWidget(self.status, 1)
        bottom.addWidget(QSizeGrip(self), 0, Qt.AlignmentFlag.AlignBottom)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 10, 6, 4)
        layout.addWidget(self.captions, 1)
        layout.addLayout(bottom)

        self.setMinimumSize(*MIN_SIZE)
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
        self.captions.show_lines(self.model.view(), self.settings.font_size)
        microphone = self.model.microphone
        warned = microphone is not None and microphone.warning
        self.warning.setText(microphone.text if microphone and warned else "")
        self.warning.setVisible(warned)
        parts = (
            self.model.status.describe(),
            self.model.copilot,
            microphone.text if microphone and not warned else None,
            self.model.message,
        )
        self.status.setText(" · ".join(part for part in parts if part))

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
    config: Config,
    model: CaptionsModel,
    session: Session,
    poster: Poster,
    on_window: Callable[[CaptionsWindow], None] = lambda window: None,
) -> tuple[Path | None, str | None]:
    """Run `session` with its captions in the window until its sources end or Ctrl+C: the
    Markdown transcript, and the error that ended the session, if any. The session's sinks
    feed `model` through `poster`, both made after `application()`."""
    app = application()
    window = captions_window(config, model)
    on_window(window)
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
    from .copilot_window import CopilotScreen  # it builds on this module

    application()
    printer = ConsolePrinter(events=False)  # statuses and the transcript location
    poster = Poster()
    model = CaptionsModel(config.caption_lines, config.show_original, config.show_mic)
    screen = CopilotScreen(model, poster.post)
    copilot = open_copilot(config, screen.view, printer.on_status)
    if copilot:
        config = replace(config, mic=True)
        for line in copilot.summary():
            printer.on_status(line)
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

    def microphone(state: MicState) -> None:
        printer.microphone(state)
        poster.post(lambda: model.set_microphone(state))

    session = Session(config, config_path, sources, sinks, title, fast, copilot, microphone)
    model.on_shown = session.metrics.shown

    def on_window(window: CaptionsWindow) -> None:
        if copilot:
            screen.start(copilot, window, config.hotkeys)

    markdown, error = show_session(config, model, session, poster, on_window)
    screen.stop()
    printer.saved(markdown)
    printer.recap(session, markdown)
    return 1 if error else 0
