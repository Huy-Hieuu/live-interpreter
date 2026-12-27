"""The suggestion panel beside the captions, and the small field for "say this in English".

The panel never takes focus. Its words are laid out once, when it appears: the Vietnamese comes
later into space that is already there, so nothing moves while it is read.
"""

from __future__ import annotations

import html
from collections.abc import Callable, Mapping

from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeyEvent, QPainter, QPaintEvent
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QVBoxLayout, QWidget

from ..copilot.coach import Coach
from ..copilot.runner import Copilot
from .app import Post
from .captions_model import CaptionsModel
from .captions_window import MIN_FONT, CaptionsWindow, keep_above_everything
from .hotkeys import Hotkeys

GAP = 8  # between the panel and the captions
MARGIN = 16
BAR = 4  # the coloured edge that tells the kind
INNER_GAP = 6
MIN_WIDTH = 560
SMALL = 0.62  # of the font size of the English
GIST_LENGTH = 1.4  # Vietnamese beside the English, measured on the scoring runs, with room
BACKGROUND = QColor(16, 17, 20, 245)
ENGLISH, VIETNAMESE = "#ffffff", "#c9ccd3"
CAREFUL = "#f2b84b"  # a risk or something he may not have noticed
COLOURS = {"question": "#6cb6ff", "asked": "#9a9da5", "typed": "#7fd6a2"}


def _wrapped(font: QFont, width: int, text: str) -> int:
    """Height of `text` in lines of `width`."""
    area = QRect(0, 0, width, 100_000)
    return QFontMetrics(font).boundingRect(area, Qt.TextFlag.TextWordWrap, text).height()


def _font(base: QFont, size: int, bold: bool = False) -> QFont:
    font = QFont(base)
    font.setPixelSize(size)
    font.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return font


class CopilotPanel(QWidget):
    """One suggestion above the captions, or below them when there is more room."""

    def __init__(self, captions: CaptionsWindow, dismissed: Callable[[], None]) -> None:
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.captions = captions
        self.dismissed = dismissed
        self.setWindowTitle("live-interpreter suggestion")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip("Click to dismiss")
        self.english = QLabel(self, wordWrap=True, textFormat=Qt.TextFormat.PlainText)
        self.english.setStyleSheet(f"color: {ENGLISH}")
        self.meaning = QLabel(self, wordWrap=True, textFormat=Qt.TextFormat.RichText)
        self.meaning.setStyleSheet(f"color: {VIETNAMESE}")
        for label in (self.english, self.meaning):
            label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.kind = "question"
        captions.installEventFilter(self)

    # The suggestion --------------------------------------------------------------------------

    def suggest(self, kind: str, say: str, vi: str, why: str) -> None:
        self.kind = kind
        size, width, above = self._place(kind, say, vi)
        left = MARGIN + BAR
        inner = width - left - MARGIN
        big = _font(self.font(), size, bold=True)
        height = _wrapped(big, inner, say)
        self.english.setFont(big)
        self.english.setText(say)
        self.english.setGeometry(left, MARGIN - 4, inner, height)
        reserved = self._meaning_height(kind, say, vi, size, inner)
        self.meaning.setGeometry(left, MARGIN - 4 + height + INNER_GAP, inner, reserved)
        self.resize(width, height + INNER_GAP + reserved + 2 * MARGIN - 8)
        self.gist(vi, why)
        self._attach(above)
        self.update()
        self.show()
        keep_above_everything(self)

    def gist(self, vi: str, why: str) -> None:
        """Fits into the space that was reserved, with smaller letters when it is long."""
        plain = f"{vi}\n{why}" if vi and why else vi or why
        size = max(MIN_FONT, round(self.english.font().pixelSize() * SMALL))
        space = self.meaning.rect()
        while (
            size > 10 and _wrapped(_font(self.font(), size), space.width(), plain) > space.height()
        ):
            size -= 1
        self.meaning.setFont(_font(self.font(), size))
        reason = f'<span style="color:{CAREFUL}">{html.escape(why)}</span>' if why else ""
        self.meaning.setText("<br>".join(part for part in (html.escape(vi), reason) if part))

    def _meaning_height(self, kind: str, say: str, vi: str, size: int, inner: int) -> int:
        small = _font(self.font(), max(MIN_FONT, round(size * SMALL)))
        expected = vi or say + " " + say[: round(len(say) * (GIST_LENGTH - 1))]
        lines = _wrapped(small, inner, expected)
        reason = 0 if kind in COLOURS else QFontMetrics(small).lineSpacing()
        return max(lines, QFontMetrics(small).lineSpacing()) + reason

    # The place -------------------------------------------------------------------------------

    def _room(self) -> tuple[QRect, int, int]:
        """The screen, and the free height above and below the captions."""
        beside = self.captions.frameGeometry()
        screen = QApplication.screenAt(beside.center()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        return area, beside.top() - area.top() - GAP, area.bottom() - beside.bottom() - GAP

    def _place(self, kind: str, say: str, vi: str) -> tuple[int, int, bool]:
        """The largest letters up to those of the captions with which everything fits, the
        width, and whether it goes above."""
        area, above, below = self._room()
        width = min(max(self.captions.width(), MIN_WIDTH), area.width())
        inner = width - 2 * MARGIN - BAR

        def height(size: int) -> int:
            english = _wrapped(_font(self.font(), size, bold=True), inner, say)
            meaning = self._meaning_height(kind, say, vi, size, inner)
            return english + INNER_GAP + meaning + 2 * MARGIN - 8

        size = self.captions.settings.font_size
        if height(size) <= above:
            return size, width, True
        room = max(above, below)
        while size > MIN_FONT and height(size) > room:
            size -= 1
        return size, width, above >= below

    def _attach(self, above: bool) -> None:
        area, _, _ = self._room()
        beside = self.captions.frameGeometry()
        x = min(max(beside.left(), area.left()), area.right() + 1 - self.width())
        y = beside.top() - GAP - self.height() if above else beside.bottom() + 1 + GAP
        self._above = above
        self.move(x, min(max(y, area.top()), area.bottom() + 1 - self.height()))

    def eventFilter(self, watched: object, event: QEvent) -> bool:
        if self.isVisible() and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            self._attach(self._above)  # goes along when he drags the captions
        return False

    # Painting and mouse ----------------------------------------------------------------------

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor(255, 255, 255, 36))  # an edge on dark backgrounds
        painter.setBrush(BACKGROUND)
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 12, 12)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLOURS.get(self.kind, CAREFUL)))
        painter.drawRoundedRect(QRect(8, MARGIN, BAR, self.height() - 2 * MARGIN), 2, 2)

    def mousePressEvent(self, event: object) -> None:
        self.dismissed()


class SayPanel(QWidget):
    """A field for what he wants to say, in Vietnamese. It can take keys while the meeting
    application stays in front, and leaves as soon as the text is sent or cancelled."""

    def __init__(self, captions: CaptionsWindow, send: Callable[[str], None]) -> None:
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        super().__init__(None, flags)
        self.captions = captions
        self.send = send
        self.setWindowTitle("live-interpreter say in English")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.field = QLineEdit()
        self.field.setPlaceholderText("Gõ tiếng Việt, Enter để có câu tiếng Anh, Esc để đóng")
        self.field.setStyleSheet(
            "QLineEdit { color: #ffffff; background: transparent; border: none; font-size: 18px;"
            " selection-background-color: #3a6ea5 }"
        )
        self.field.returnPressed.connect(self._entered)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(MARGIN, 12, MARGIN, 12)
        layout.addWidget(self.field)

    def open(self) -> None:
        if not self.isVisible():
            self.field.clear()
        beside = self.captions.frameGeometry()
        area = self.captions.screen().availableGeometry()
        self.resize(max(self.captions.width(), MIN_WIDTH), self.sizeHint().height())
        y = beside.top() - GAP - self.height()
        self.move(beside.left(), y if y >= area.top() else beside.bottom() + 1 + GAP)
        self.show()
        keep_above_everything(self, take_keys=True)
        self.activateWindow()
        self.field.setFocus()

    def _entered(self) -> None:
        text = self.field.text().strip()
        self.hide()
        if text:
            self.send(text)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.hide()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor(COLOURS["typed"]))
        painter.setBrush(BACKGROUND)
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 12, 12)


class _View:
    """The screen as the session thread sees it: every call goes on to the user interface."""

    def __init__(self, screen: CopilotScreen) -> None:
        self.screen = screen

    def _post(self, action: Callable[[CopilotPanel], None]) -> None:
        def run() -> None:
            if self.screen.panel:
                action(self.screen.panel)

        self.screen.post(run)

    def show(self, kind: str, say: str, vi: str, why: str) -> None:
        self._post(lambda panel: panel.suggest(kind, say, vi, why))

    def gist(self, vi: str, why: str) -> None:
        self._post(lambda panel: panel.gist(vi, why))

    def hide(self) -> None:
        self._post(lambda panel: panel.hide())

    def beside(self, about: str, kind: str, say: str, vi: str, why: str) -> None:
        pass  # this window has no list

    def notice(self, text: str) -> None:
        self.screen.post(lambda: self.screen.notice(text))


class CopilotScreen:
    """Panel, input field and hotkeys, from the start of a session with the copilot to its end.
    All methods run on the user interface thread; `view` may be used from any thread."""

    def __init__(self, model: CaptionsModel, post: Post) -> None:
        self.model = model
        self.post = post
        self.view = _View(self)
        self.copilot: Copilot | None = None
        self.panel: CopilotPanel | None = None
        self.field: SayPanel | None = None
        self.hotkeys = Hotkeys()

    def start(self, copilot: Copilot, window: CaptionsWindow, hotkeys: Mapping[str, str]) -> None:
        self.stop()
        self.copilot = copilot
        self.panel = CopilotPanel(window, self.dismiss)
        self.field = SayPanel(window, self._say)
        self.notice("")
        problems = self.hotkeys.register(
            [(hotkeys[name], action) for _, name, action in self.actions() if hotkeys[name]]
        )
        problems += copilot.left_out()
        if problems:
            self.model.on_status("; ".join(problems))

    def stop(self) -> None:
        self.hotkeys.release()
        for widget in (self.panel, self.field):
            if widget:
                widget.close()
                widget.deleteLater()
        if self.copilot:
            self.model.set_copilot("")
        self.copilot = self.panel = self.field = None

    def notice(self, text: str) -> None:
        """What the copilot has to say about itself; its normal state when that is nothing."""
        if self.copilot:
            self.model.set_copilot(text or self.copilot.label())

    def actions(self) -> list[tuple[str, str, Callable[[], None]]]:
        """What he can ask for: text for the menu, name in the configuration, action."""
        return [
            ("Help me now", "help", self.help),
            ("What did they just ask?", "asked", self.what_was_asked),
            ("Say this in English…", "say", self.type),
            ("Dismiss the suggestion", "dismiss", self.dismiss),
        ]

    def type(self) -> None:
        if self.field:
            self.field.open()

    def help(self) -> None:
        self._call(Coach.help)

    def what_was_asked(self) -> None:
        self._call(Coach.what_was_asked)

    def dismiss(self) -> None:
        self._call(Coach.dismiss)

    def _say(self, typed: str) -> None:
        self._call(lambda coach: coach.say_in_english(typed))

    def _call(self, action: Callable[[Coach], None]) -> None:
        if self.copilot:
            self.copilot.call(action)
