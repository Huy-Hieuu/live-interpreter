"""The Qt caption window, offscreen: it paints the view model and remembers its appearance."""

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt, QVariantAnimation  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from live_interpreter.client.status import Status  # noqa: E402
from live_interpreter.client.ui.captions_model import (  # noqa: E402
    CaptionLine,
    CaptionSettings,
    CaptionsModel,
)
from live_interpreter.client.ui.captions_window import (  # noqa: E402
    CaptionsWindow,
    Row,
    caption_html,
)
from live_interpreter.protocol import Final, Partial, Translation  # noqa: E402


@pytest.fixture(scope="module")
def app() -> QApplication:
    existing = QApplication.instance()
    return existing if isinstance(existing, QApplication) else QApplication([])


def window(path: Path, model: CaptionsModel | None = None) -> CaptionsWindow:
    return CaptionsWindow(model or CaptionsModel(), CaptionSettings.load(path, False), path)


def wait_for_rest(w: CaptionsWindow) -> None:
    (glide,) = w.captions.findChildren(QVariantAnimation)
    while glide.state() == QVariantAnimation.State.Running:
        QTest.qWait(10)


def test_window_renders_the_view_model(app: QApplication, tmp_path: Path) -> None:
    model = CaptionsModel(show_original=True)
    w = window(tmp_path / "captions.json", model)
    w.set_show_original(True)
    model.on_state(Status("live", "local"))
    model.on_event("system", Final(seg=1, start_ms=0, end_ms=900, text="Hello all", committed_ms=0))
    model.on_event("system", Translation(seg=1, text="Xin chào mọi người"))
    model.on_event("system", Partial(seg=2, start_ms=1000, end_ms=1400, text="next one", stable=4))
    w.show()
    app.processEvents()
    text = w.captions.document.toHtml()
    assert "Xin chào mọi người" in text and "Hello all" in text
    assert "font-style:italic" in text and "next one" not in text  # split at the stable prefix
    assert w.status.text() == "live on local"
    image = w.grab().toImage()
    assert not image.isNull() and image.pixelColor(w.width() // 2, 4).alpha() > 0
    w.close()


def test_newest_caption_is_in_view_and_shown_text_moves_only_for_it(
    app: QApplication, tmp_path: Path
) -> None:
    model = CaptionsModel()
    w = window(tmp_path / "captions.json", model)
    w.show()
    app.processEvents()

    def settle() -> dict[int, list[Row]]:
        """The rows by caption, once the text has come to rest."""
        wait_for_rest(w)
        rows = w.captions.rows()
        return {seg: [r for r in rows if r.seg == seg] for seg in {r.seg for r in rows}}

    text = "Một câu dài hơn một dòng trong cửa sổ phụ đề. " * 3
    before: dict[int, list[Row]] = {}
    moved = []
    for seg in range(1, 8):
        model.on_event("system", Final(seg=seg, start_ms=0, end_ms=1, text="x", committed_ms=0))
        model.on_event("system", Translation(seg=seg, text=text.strip() if seg % 2 else "Vâng."))
        shown = settle()
        assert "".join(r.text for r in shown[seg]) == (text.strip() if seg % 2 else "Vâng.")
        kept = [(old, new) for s in before.keys() & shown.keys() for old in before[s]
                for new in shown[s] if new.start == old.start]  # fmt: skip
        assert all(new.top <= old.top for old, new in kept)  # never back down
        moved.append(any(new.top != old.top for old, new in kept))
        before = shown
    assert not moved[1] and moved[2]  # the short second caption fits, the long third does not
    w.close()


def test_text_larger_than_the_window_is_still_shown(app: QApplication, tmp_path: Path) -> None:
    model = CaptionsModel()
    w = window(tmp_path / "captions.json", model)
    w.set_font_size(64)
    w.resize(240, 80)
    w.show()
    app.processEvents()
    model.on_event("system", Final(seg=1, start_ms=0, end_ms=1, text="x", committed_ms=0))
    model.on_event("system", Translation(seg=1, text="Vâng."))
    wait_for_rest(w)
    image = w.grab(w.captions.geometry()).toImage()
    assert any(
        image.pixelColor(x, y).lightness() > 200
        for x in range(image.width())
        for y in range(image.height())
    )
    w.close()


def test_window_stays_on_top_without_taking_focus(app: QApplication, tmp_path: Path) -> None:
    w = window(tmp_path / "captions.json")
    flags = w.windowFlags()
    for flag in (
        Qt.WindowType.FramelessWindowHint,
        Qt.WindowType.WindowStaysOnTopHint,
        Qt.WindowType.WindowDoesNotAcceptFocus,
    ):
        assert flags & flag
    assert w.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert w.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert w.focusPolicy() == Qt.FocusPolicy.NoFocus


def test_settings_round_trip_between_runs(app: QApplication, tmp_path: Path) -> None:
    path = tmp_path / "captions.json"
    first = window(path)
    first.show()
    first.setGeometry(140, 260, 600, 150)
    menu = {action.text(): action for action in first.context_menu().actions()}
    menu["Larger text"].trigger()
    menu["More transparent"].trigger()
    menu["Show original"].trigger()
    first.close()  # saves at once, as on quit

    model = CaptionsModel()
    second = window(path, model)
    geometry = second.geometry()
    assert (geometry.x(), geometry.y(), geometry.width(), geometry.height()) == (140, 260, 600, 150)
    assert (second.settings.font_size, second.settings.opacity) == (26, 0.65)
    assert second.settings.show_original and model.show_original
    second.close()


def test_broken_settings_file_gives_the_defaults(tmp_path: Path) -> None:
    path = tmp_path / "captions.json"
    path.write_text("{not json")
    assert CaptionSettings.load(path, True) == CaptionSettings(show_original=True)


def test_caption_html_escapes_text_and_marks_missing_translations() -> None:
    html = caption_html(
        [CaptionLine("<b>x</b>", untranslated=True), CaptionLine("dịch", original="a & b")], 24
    )
    assert "&lt;b&gt;x&lt;/b&gt;" in html and "(not translated)" in html
    assert "a &amp; b" in html and "dịch" in html
