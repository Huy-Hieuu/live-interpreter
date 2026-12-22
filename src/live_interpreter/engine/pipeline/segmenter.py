"""Groups confirmed words into segments, the units of translation."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from live_interpreter.engine.ports import Word

SENTENCE_END = (".", "?", "!")
CLAUSE_END = (",", ";", ":")
# "Dr.", "J.", "U.S.", "p.m.": the full stop belongs to the word. When such a word does end a
# sentence, the next pause closes the segment.
ABBREVIATION = re.compile(r"[\"'“‘(\[]*(?:(?:[A-Za-z]\.)+|(?:Mr|Mrs|Ms|Dr|Prof|St|vs)\.)")
MAX_SEGMENT_MS = 15_000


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
        self._clause = 0  # word count through the last clause boundary

    def stable_text(self) -> str:
        # A later length cut can move the words after the last clause to the next segment.
        return join(self.words[: self._clause] if self._clause else self.words)

    def open_start_ms(self) -> int | None:
        return self.words[0].start_ms if self.words else None

    def add(self, words: Sequence[Word]) -> list[Segment]:
        """Close sentences, cutting first at the last clause if adding a word would exceed 15 s."""
        closed: list[Segment] = []
        for word in words:
            while self.words and word.end_ms - self.words[0].start_ms > MAX_SEGMENT_MS:
                closed.append(self._close(self._clause or len(self.words)))
            self.words.append(word)
            ending = word.text.rstrip(" \"'’”)]}")
            if ending.endswith(SENTENCE_END) and not ABBREVIATION.fullmatch(ending.strip()):
                closed.append(self._close(len(self.words)))
            elif ending.endswith(CLAUSE_END):
                self._clause = len(self.words)
        return closed

    def flush(self) -> Segment | None:
        """Close the open segment, if any: the utterance or the stream has ended."""
        return self._close(len(self.words)) if self.words else None

    def _close(self, count: int) -> Segment:
        if count == len(self.words):
            words, self.words = self.words, []
        else:
            words, self.words = self.words[:count], self.words[count:]
        self._clause = 0
        return Segment(words[0].start_ms, words[-1].end_ms, join(words))
