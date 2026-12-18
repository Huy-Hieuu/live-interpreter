"""Groups confirmed words into segments, the units of translation."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from live_interpreter.engine.ports import Word

SENTENCE_END = (".", "?", "!")


@dataclass(frozen=True)
class Segment:
    start_ms: int
    end_ms: int
    text: str


def join(words: Sequence[Word]) -> str:
    return " ".join(w.text.strip() for w in words)


class Segmenter:
    """Holds the confirmed words of the open segment; times are on the session timeline."""

    def __init__(self) -> None:
        self.words: list[Word] = []

    def open_start_ms(self) -> int | None:
        return self.words[0].start_ms if self.words else None

    def add(self, words: Sequence[Word]) -> list[Segment]:
        """Add confirmed words; return the segments they close, cut at each sentence end."""
        closed: list[Segment] = []
        for word in words:
            self.words.append(word)
            if word.text.rstrip().endswith(SENTENCE_END):
                closed.append(self._close())
        return closed

    def flush(self) -> Segment | None:
        """Close the open segment, if any: the utterance or the stream has ended."""
        return self._close() if self.words else None

    def _close(self) -> Segment:
        words, self.words = self.words, []
        return Segment(words[0].start_ms, words[-1].end_ms, join(words))
