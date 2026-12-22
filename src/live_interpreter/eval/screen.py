"""What a viewer of the caption window experiences: how soon the Vietnamese of each spoken
phrase can be read, and how calm the text is once it is there."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from live_interpreter.protocol import Final, Translation

from .metrics import Received, Sent, percentiles, sent_at

if TYPE_CHECKING:
    from live_interpreter.client.ui.captions_window import Row

MOVE_PX = 2
MOVE_GAP_S = 0.3  # samples of one scroll animation are one movement


@dataclass(frozen=True)
class Frame:
    at: float  # time.monotonic()
    rows: list[Row]


def _characters(frame: Frame) -> dict[tuple[int, int], tuple[str, int]]:
    """Each visible character by caption and place in it, with its height in the window."""
    return {
        (row.seg, row.start + i): (char, row.top)
        for row in frame.rows
        for i, char in enumerate(row.text)
    }


def score_screen(
    frames: Sequence[Frame], received: Sequence[Received], sent: Sequence[Sent]
) -> dict[str, Any]:
    """Latencies count from the end of the phrase (final segment) in the audio, also when its
    words show up later only because the window was full; failed translations are left out."""
    phrases = {r.event.seg: r.event for r in received if isinstance(r.event, Final)}
    translated = {
        r.event.seg: r.event.text
        for r in received
        if isinstance(r.event, Translation) and r.event.text
    }
    first: dict[int, float] = {}
    full: dict[int, float] = {}
    gone: dict[int, float] = {}
    rewrites = 0
    moved_at: list[float] = []
    before: dict[tuple[int, int], tuple[str, int]] = {}
    for frame in frames:
        texts: dict[int, str] = {}
        for row in frame.rows:
            texts[row.seg] = texts.get(row.seg, "") + row.text
        for seg, text in texts.items():
            first.setdefault(seg, frame.at)
            if text.strip() == translated.get(seg):
                full.setdefault(seg, frame.at)
        for seg in first.keys() - texts.keys():
            gone.setdefault(seg, frame.at)
        now = _characters(frame)
        kept = [(old, now[key]) for key, old in before.items() if key in now]
        rewrites += any(old[0] != new[0] for old, new in kept)
        if any(abs(old[1] - new[1]) > MOVE_PX for old, new in kept):
            moved_at.append(frame.at)
        before = now
    moves = sum(1 for i, at in enumerate(moved_at) if i == 0 or at - moved_at[i - 1] > MOVE_GAP_S)

    def waits(shown: dict[int, float]) -> dict[str, int] | None:
        return percentiles(
            [
                1000 * (at - sent_at(sent, phrases[seg].end_ms))
                for seg, at in shown.items()
                if seg in translated
            ]
        )

    return {
        "first_words_ms": waits(first),
        "full_line_ms": waits(full),
        "phrases": len(translated),
        "never_fully_visible": len(translated.keys() - full.keys()),
        "rewrites": rewrites,  # times that shown words were replaced by others
        "moves": moves,  # times that text already shown changed its place
        # reading speed needed, in characters per second, of captions that have left the window
        "reading_cps": percentiles(
            [len(translated[seg]) / (gone[seg] - first[seg]) for seg in gone if seg in translated]
        ),
    }
