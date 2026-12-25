"""Hotkeys of the copilot: reading them from the configuration, and what macOS says about them."""

import sys

import pytest

from live_interpreter.client.ui.hotkeys import Hotkeys, label, parse


def test_a_hotkey_is_read_from_its_text() -> None:
    assert parse("Ctrl + Option + H") == (4, 0x1800)
    assert label("option+ctrl+h") == "\u2303\u2325H"


@pytest.mark.parametrize("keys", ["h", "ctrl+", "ctrl+option", "hyper+h", "ctrl+f13", ""])
def test_a_wrong_hotkey_is_rejected(keys: str) -> None:
    with pytest.raises(ValueError, match="is not a hotkey"):
        parse(keys)


@pytest.mark.skipif(sys.platform != "darwin", reason="hotkeys of macOS")
def test_a_taken_hotkey_is_named_and_the_others_work() -> None:
    other, ours = Hotkeys(), Hotkeys()
    taken, free = "ctrl+option+shift+cmd+7", "ctrl+option+shift+cmd+8"
    try:
        assert other.register([(taken, lambda: None)]) == []
        problems = ours.register([(taken, lambda: None), ("f", lambda: None), (free, lambda: None)])
        assert len(problems) == 2
        assert label(taken) in problems[0]
        assert "'f'" in problems[1]
        # The free one is really held: nobody else can have it until it is released
        assert len(Hotkeys().register([(free, lambda: None)])) == 1
        ours.release()
        assert ours.register([(free, lambda: None)]) == []
    finally:
        other.release()
        ours.release()
