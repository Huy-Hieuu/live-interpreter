"""Joins the words of two recognitions of the same voice. Pure.

The recognition of macOS gives its words in steps of about a second. A second one that runs half a
step apart has the last words up to half a second sooner. The first one stays the only source of
lines; the second only adds the words that the first one does not have yet.
"""

from __future__ import annotations

import re

KEPT = 60  # words of the second one, more than both can be apart
TAIL = 4  # words that have to agree before new ones are added
MOST = 8  # more new words than fit into a step mean that the wrong place was found


def _key(word: str) -> str:
    return re.sub(r"[^\w']", "", word.lower())


class Ahead:
    def __init__(self) -> None:
        self._said: list[str] = []  # by the second one, in segments that are final
        self._open: list[str] = []
        self._before: list[str] = []  # the end of the final segments of the first one
        self._now: list[str] = []

    def first(self, text: str, final: bool) -> None:
        self._now = text.split()
        if final:
            self._before = [*self._before, *self._now][-TAIL:]
            self._now = []

    def second(self, text: str, final: bool) -> None:
        self._open = text.split()
        if final:
            self._said = [*self._said, *self._open][-KEPT:]
            self._open = []

    def text(self) -> str:
        """The open segment of the first one with the words that only the second one has; empty
        when there are none."""
        heard = [*self._said, *self._open]
        keys = [_key(word) for word in heard]
        mine = [*self._before, *self._now]
        # The last word can be cut: "includ"
        for cut in (0, 1) if self._now else (0,):
            tail = [_key(word) for word in mine[: len(mine) - cut][-TAIL:]]
            for size in range(len(tail), 1, -1):
                for at in range(len(keys) - size, -1, -1):
                    if keys[at : at + size] == tail[-size:]:
                        more = heard[at + size :]
                        if len(more) > MOST or len(more) <= cut:
                            return ""
                        if cut and not _key(more[0]).startswith(_key(self._now[-1])):
                            return ""
                        return " ".join([*self._now[: len(self._now) - cut], *more])
        return ""
