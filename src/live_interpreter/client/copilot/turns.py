"""What both sides said: complete lines, the words of the other side that nobody has reacted to
yet, and the echo of the loudspeakers in the microphone. Pure: no clock, no input or output."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from live_interpreter.protocol import Final, Partial

THEM, ME = "them", "me"
ECHO_WORDS = 4  # shorter matches may be a person who repeats the other's words
ECHO_SHARE = 0.8
ECHO_WINDOW_MS = 3000
ECHO_EARLY_MS = 300  # the start of speech is found a little earlier in one source than the other
EARLY_ECHO_MS = 1000  # one decode step
KEPT_CHARS = 3000  # of the call, word for word, in a request

_WORD = re.compile(r"[\w']+")
# Words that keep the listener's place but answer nothing
_FILLER = re.compile(
    r"\b(?:yeah|yes|yep|yup|no|nope|ok|okay|right|sure|fine|cool|great|nice|good|perfect|alright"
    r"|exactly|absolutely|wow|oh|ah|uh|um|hm+|mm+|uh-huh|mm-hmm|hmm+|ha|haha|well|so|and|but|i see"
    r"|got it|of course|thanks|thank you|let me (?:see|think)|good question|really|you know"
    r"|one (?:moment|second))\b",
    re.IGNORECASE,
)
_UNFINISHED = re.compile(
    r"(?:[,;:-]|\b(?:and|or|but|so|because|if|when|that|the|a|an|to|of|for|with|about|is|are|was"
    r"|i|we|you|um|uh|hmm|my|your|our|in|on|at|from|whether|like))[.\s…]*$",
    re.IGNORECASE,
)
QUIET_S = {"question": 0.0, "complete": 0.7, "unfinished": 1.5}


def words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def substance(text: str) -> int:
    """How many words are left without fillers and acknowledgements."""
    return len(words(_FILLER.sub(" ", text.replace("-", " "))))


def quiet_needed(text: str) -> float:
    """Seconds without speech after which the speaker has finished."""
    text = text.rstrip()
    if text.endswith("?"):
        return QUIET_S["question"]
    if _UNFINISHED.search(text) or text[-1:] not in ".!":
        return QUIET_S["unfinished"]
    return QUIET_S["complete"]


def common(short: list[str], long: list[str]) -> int:
    """Length of the longest common subsequence: the words that appear in the same order."""
    row = [0] * (len(long) + 1)
    for word in short:
        before = 0
        for i, other in enumerate(long, 1):
            before, row[i] = row[i], before + 1 if word == other else max(row[i], row[i - 1])
    return row[-1]


@dataclass(frozen=True)
class Line:
    who: str
    text: str
    start_ms: int
    end_ms: int
    seg: int = 0


def is_echo(mine: Partial | Final | Line, theirs: Iterable[Line]) -> bool:
    """Whether the microphone picked up the other side from the loudspeakers."""
    said = words(mine.text)
    # Only what was said at the same moment: people do repeat each other's words afterwards
    near = [
        line
        for line in theirs
        if line.start_ms <= mine.end_ms and mine.start_ms <= line.end_ms + ECHO_WINDOW_MS
    ]
    # Recognition can begin a line in the pause before it, so a long line only has to overlap
    half = (mine.end_ms - mine.start_ms) / 2 if len(said) >= ECHO_WORDS else float("inf")
    while_speaking = any(
        line.start_ms - ECHO_EARLY_MS <= mine.start_ms < line.end_ms
        or min(mine.end_ms, line.end_ms) - max(mine.start_ms, line.start_ms) > half
        for line in near
    )
    if not said or not while_speaking:
        return False
    heard = [word for line in near for word in words(line.text)]
    needed = ECHO_SHARE if len(said) >= ECHO_WORDS else 1.0
    return common(said, heard) >= needed * len(said)


class Turns:
    def __init__(self) -> None:
        self.lines: list[Line] = []
        self.fresh: list[str] = []  # finals of the other side since the last turn
        self.open = ""  # what the other side is saying right now, in this turn
        self.echoes = 0
        self._partial: Line | None = None  # the same with what an earlier turn dealt with
        self._dealt = (0, 0)  # segment, and how many of its words belong to earlier turns

    def heard(self, msg: Partial | Final) -> None:
        """Speech of the other side."""
        line = Line(THEM, msg.text, msg.start_ms, msg.end_ms, msg.seg)
        seg, count = self._dealt
        text = " ".join(msg.text.split()[count:]) if msg.seg == seg else msg.text
        if isinstance(msg, Partial):
            self.open, self._partial = text, line
        else:
            self.open, self._partial = "", None
            self.lines.append(line)
            if text:
                self.fresh.append(text)

    def text(self) -> str:
        """What the other side said in this turn, up to the last recognised word."""
        return " ".join([*self.fresh, self.open]).strip()

    def latest(self) -> str:
        """What the other side said last, also when it has been dealt with."""
        if text := self.text() or self.unclosed():
            return text
        return next((line.text for line in self.recent()[::-1] if line.who == THEM), "")

    def unclosed(self) -> str:
        """The segment that is still open, also when its words have been dealt with."""
        return self._partial.text if self._partial else ""

    def next_turn(self) -> None:
        """Everything heard so far is dealt with, also the words of a segment that is still
        open: they come again in its next partials and its final."""
        self.fresh.clear()
        self.open = ""
        if self._partial:
            self._dealt = (self._partial.seg, len(self._partial.text.split()))

    def spoken(self, msg: Partial | Final) -> bool:
        """Speech in the microphone; True when the user himself says something of substance."""
        if self.is_echo(msg):
            self.echoes += isinstance(msg, Final)
            return False
        if self.echoes and isinstance(msg, Partial) and self._may_be_early_echo(msg):
            return False
        if isinstance(msg, Final):
            self.lines.append(Line(ME, msg.text, msg.start_ms, msg.end_ms))
        return substance(msg.text) >= 3

    def _may_be_early_echo(self, msg: Partial) -> bool:
        """With loudspeakers, the microphone can be recognised before the words that it picked
        up. The next partial or the final then tells which it was."""
        heard = max((line.end_ms for line in self.lines if line.who == THEM), default=0)
        if self._partial:
            heard = max(heard, self._partial.end_ms)
        return msg.start_ms <= heard + EARLY_ECHO_MS

    def is_echo(self, msg: Partial | Final) -> bool:
        """Whether the microphone only repeats what the loudspeakers just said."""
        near = [line for line in (*self.lines[-20:], self._partial) if line and line.who == THEM]
        return is_echo(msg, near)

    def recent(self, limit: int = KEPT_CHARS) -> list[Line]:
        """The latest lines before the current turn; lines of one speaker are joined."""
        end = len(self.lines)
        for _ in self.fresh:  # they are the last lines of the other side
            end -= 1
            while end > 0 and self.lines[end].who != THEM:
                end -= 1
        joined: list[Line] = []
        size = 0
        for line in reversed(self.lines[:end]):
            size += len(line.text)
            if size > limit:
                break
            if joined and joined[-1].who == line.who:
                last = joined[-1]
                joined[-1] = Line(line.who, f"{line.text} {last.text}", line.start_ms, last.end_ms)
            else:
                joined.append(line)
        return joined[::-1]

    def said_by_him(self) -> str:
        return " ".join(line.text for line in self.lines if line.who == ME)

    def said(self) -> str:
        """The whole call as text, to look up what is already known."""
        return " ".join([*(line.text for line in self.lines), self.unclosed()])
