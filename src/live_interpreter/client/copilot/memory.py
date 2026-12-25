"""What was said before the part of the call that a request holds word for word: the sentences
that matter for the present turn. Pure.

They are quoted and never summed up. So nothing in them is invented, no request is spent on
them, and their number does not grow with the length of the call.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from .figures import figures
from .turns import ME, Line, words

LIMIT = 2000  # characters
MAX_SENTENCE = 240
_PROMISE = re.compile(
    r"\b(?:i'll|we'll|i will|we will|i can|we can|agreed|agree|promise|deal|decided|let's)\b",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
# Say nothing about the subject of a sentence
_COMMON = frozenset(
    re.findall(
        r"\w+",
        """
        about after again also anything because been before being both could does doing done
        down each even every first from getting give going good great have having here into just
        know like little long look made make many maybe mean more most much need next okay only
        other over people please really right said same should since some something still such
        sure take talk than thank thanks that their them then there these they thing things
        think this those time today very want well were what when where which while will with
        would yeah your
        """,
    )
)


def _subjects(text: str) -> frozenset[str]:
    """The words that say what a sentence is about, without their endings."""
    return frozenset(
        re.sub(r"(?:'s|ing|ed|es|s|e)$", "", word)
        for word in words(text)
        if len(word) > 3 and word not in _COMMON
    )


@dataclass(frozen=True)
class _Fact:
    who: str
    text: str
    end_ms: int
    subjects: frozenset[str]
    weight: int  # figures and promises are worth keeping without a common subject


class Memory:
    def __init__(self) -> None:
        self._facts: list[_Fact] = []
        self._read = 0  # lines

    def _learn(self, lines: Sequence[Line]) -> None:
        for line in lines[self._read :]:
            before = self._facts[-1] if self._facts else None
            for text in _SENTENCE.split(line.text):
                subjects = _subjects(text)
                if before and before.text.endswith("?") and before.who != line.who == ME:
                    subjects |= before.subjects  # his answer belongs to the question
                weight = bool(figures(text)) + bool(_PROMISE.search(text))
                fact = _Fact(line.who, text[:MAX_SENTENCE], line.end_ms, subjects, weight)
                if subjects or weight:
                    self._facts.append(fact)
        self._read = len(lines)

    def recall(self, lines: Sequence[Line], before_ms: int, now: str) -> list[Line]:
        """Sentences that ended before `before_ms`, in the order of the call."""
        self._learn(lines)
        wanted = _subjects(now)
        ranked = sorted(
            (
                (2 * len(wanted & fact.subjects) + fact.weight, i)
                for i, fact in enumerate(self._facts)
                if fact.end_ms < before_ms and (fact.weight or wanted & fact.subjects)
            ),
            reverse=True,
        )
        chosen: list[int] = []
        room = LIMIT
        for _, i in ranked:
            room -= len(self._facts[i].text)
            if room < 0:
                break
            chosen.append(i)
        facts = [self._facts[i] for i in sorted(chosen)]
        return [Line(f.who, f.text, f.end_ms, f.end_ms) for f in facts]
