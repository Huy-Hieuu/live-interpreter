"""The suggestion panel and the input field, offscreen: nothing moves, nothing is cut off."""

from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QRect, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from live_interpreter.client.audio.mic import HEARD, SILENT  # noqa: E402
from live_interpreter.client.status import Status  # noqa: E402
from live_interpreter.client.ui import copilot_window  # noqa: E402
from live_interpreter.client.ui.captions_model import (  # noqa: E402
    CaptionSettings,
    CaptionsModel,
)
from live_interpreter.client.ui.captions_window import (  # noqa: E402
    MAX_FONT,
    MIN_FONT,
    CaptionsWindow,
)
from live_interpreter.client.ui.copilot_window import (  # noqa: E402
    GAP,
    CopilotPanel,
    CopilotScreen,
    SayPanel,
)

SAY = "I can start in June."
LONG = (
    "I cannot promise the first of October before the contract is signed, but the first version "
    "takes six weeks, so we could start with the product list next Monday."
)
LONG_VI = (
    "Tôi chưa thể hứa ngày một tháng Mười trước khi ký hợp đồng, nhưng bản đầu mất sáu tuần, nên "
    "mình có thể bắt đầu với danh sách sản phẩm vào thứ Hai tới."
)
WHY = "Họ muốn mình cam kết ngày trước khi ký hợp đồng"
NO_KEYS = {"help": "", "asked": "", "say": "", "dismiss": ""}
SCREEN = QRect(0, 25, 1280, 775)


@pytest.fixture(scope="module")
def app() -> QApplication:
    existing = QApplication.instance()
    return existing if isinstance(existing, QApplication) else QApplication([])


@pytest.fixture
def captions(app: QApplication, tmp_path: Path) -> CaptionsWindow:
    path = tmp_path / "window.json"
    window = CaptionsWindow(CaptionsModel(), CaptionSettings.load(path, False), path)
    window.setGeometry(280, 590, 720, 170)
    window.show()
    return window


def small_screen(panel: CopilotPanel, monkeypatch: pytest.MonkeyPatch) -> None:
    beside = panel.captions.frameGeometry()
    room = (SCREEN, beside.top() - SCREEN.top() - GAP, SCREEN.bottom() - beside.bottom() - GAP)
    monkeypatch.setattr(panel, "_room", lambda: room)


def needed(label: QLabel) -> int:
    return label.heightForWidth(label.width())


def test_nothing_moves_when_the_vietnamese_arrives(
    captions: CaptionsWindow, monkeypatch: pytest.MonkeyPatch
) -> None:
    panel = CopilotPanel(captions, lambda: None)
    small_screen(panel, monkeypatch)
    before = captions.geometry()
    panel.suggest("risk", LONG, "", "")
    places = [w.geometry() for w in (panel, panel.english, panel.meaning)]
    panel.gist(LONG_VI, WHY)
    QTest.qWait(20)
    assert [w.geometry() for w in (panel, panel.english, panel.meaning)] == places
    assert panel.english.text() == LONG
    assert "cam kết" in panel.meaning.text()
    assert needed(panel.meaning) <= panel.meaning.height()
    panel.hide()
    assert captions.geometry() == before


@pytest.mark.parametrize("font_size", range(MIN_FONT, MAX_FONT + 1, 4))
@pytest.mark.parametrize("place", [(280, 590, 720, 170), (20, 30, 560, 170), (90, 460, 1100, 300)])
def test_the_longest_suggestion_fits_on_a_small_screen(
    captions: CaptionsWindow,
    monkeypatch: pytest.MonkeyPatch,
    font_size: int,
    place: tuple[int, int, int, int],
) -> None:
    captions.settings.font_size = font_size
    captions.setGeometry(*place)
    panel = CopilotPanel(captions, lambda: None)
    small_screen(panel, monkeypatch)
    panel.suggest("risk", LONG, LONG_VI, WHY)
    assert SCREEN.contains(panel.geometry())
    assert not panel.geometry().intersects(captions.frameGeometry())
    for label in (panel.english, panel.meaning):
        assert needed(label) <= label.height()
        assert panel.rect().contains(label.geometry())
    assert not panel.english.geometry().intersects(panel.meaning.geometry())
    assert panel.english.font().pixelSize() >= MIN_FONT


def luminance(color: QColor) -> float:
    parts = (color.redF(), color.greenF(), color.blueF())
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


@pytest.mark.parametrize("behind", ["white", "black"])
def test_the_text_is_readable_on_light_and_dark_backgrounds(
    captions: CaptionsWindow, behind: str
) -> None:
    panel = CopilotPanel(captions, lambda: None)
    panel.suggest("risk", SAY, "Tháng Sáu", WHY)
    image = QImage(panel.size(), QImage.Format.Format_ARGB32)
    image.fill(QColor(behind))
    painter = QPainter(image)
    panel.render(painter, QPoint())
    painter.end()
    background = luminance(image.pixelColor(panel.width() // 2, 4))
    for color in (copilot_window.ENGLISH, copilot_window.VIETNAMESE, copilot_window.CAREFUL):
        assert (luminance(QColor(color)) + 0.05) / (background + 0.05) >= 7, color


def test_the_panel_takes_no_focus_and_a_click_dismisses(captions: CaptionsWindow) -> None:
    dismissed = []
    panel = CopilotPanel(captions, lambda: dismissed.append(True))
    panel.suggest("question", SAY, "", "")
    assert panel.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    assert panel.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    QTest.mouseClick(panel, Qt.MouseButton.LeftButton)
    assert dismissed == [True]


def test_the_field_sends_once_and_leaves(captions: CaptionsWindow) -> None:
    sent: list[str] = []
    field = SayPanel(captions, sent.append)
    field.open()
    QTest.keyClicks(field.field, "gia khong giam")
    field.open()  # the hotkey again does not lose what he typed
    QTest.keyClick(field.field, Qt.Key.Key_Return)
    assert sent == ["gia khong giam"]
    assert not field.isVisible()
    field.open()
    assert field.field.text() == ""
    QTest.keyClicks(field.field, "sai")
    QTest.keyClick(field.field, Qt.Key.Key_Escape)
    assert not field.isVisible()
    assert len(sent) == 1


class FakeCopilot:
    recipient = "Anthropic"

    def __init__(self) -> None:
        self.notes = type("Notes", (), {"dropped": 0})()
        self.actions: list[Any] = []

    def label(self) -> str:
        return "copilot: text goes to Anthropic"

    def call(self, action: Any) -> None:
        self.actions.append(action)


def test_a_microphone_problem_stands_first_and_leaves_when_it_is_solved(
    captions: CaptionsWindow,
) -> None:
    captions.resize(420, 120)
    captions.model.set_microphone(HEARD)
    assert "hears you" in captions.status.text() and not captions.warning.isVisible()
    captions.model.set_microphone(SILENT)
    QApplication.processEvents()
    assert captions.warning.isVisible() and captions.warning.text() == SILENT.text
    assert captions.warning.width() >= captions.warning.sizeHint().width()
    assert captions.warning.geometry().right() < captions.status.geometry().left()
    captions.model.on_state(Status("stopped"))
    assert not captions.warning.isVisible()


def test_the_receiver_of_the_text_is_visible_during_the_session(captions: CaptionsWindow) -> None:
    model = captions.model
    screen = CopilotScreen(model, lambda call: call())
    fake: Any = FakeCopilot()
    screen.start(fake, captions, NO_KEYS)
    assert "Anthropic" in captions.status.text()
    screen.view.show("question", SAY, "", "")
    screen.view.notice("copilot error: no connection")
    assert "no connection" in captions.status.text()
    screen.view.notice("")
    assert "Anthropic" in captions.status.text()
    panel = screen.panel
    assert panel
    assert panel.isVisible()
    for _, _, action in screen.actions():
        action()
    assert len(fake.actions) == 3  # the field for his own words waits for them
    screen.stop()
    assert "copilot" not in captions.status.text()
    screen.view.show("question", SAY, "", "")  # late words of the session change nothing
    assert screen.panel is None


def test_a_wrong_hotkey_is_reported_when_the_session_starts(captions: CaptionsWindow) -> None:
    screen = CopilotScreen(captions.model, lambda call: call())
    fake: Any = FakeCopilot()
    screen.start(fake, captions, {**NO_KEYS, "help": "hyper+h"})
    assert captions.model.message
    screen.stop()
