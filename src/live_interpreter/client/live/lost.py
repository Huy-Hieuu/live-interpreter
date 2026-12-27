"""Notices when the client is heard only by the microphone, because the sound of the Mac has
stopped coming or the call runs on another device. Pure.

A silent Mac is normal while he speaks himself. So this looks at whose voice it can be:
- with headphones the microphone never hears the client, so it is him;
- with loudspeakers it has heard the client before, at a loudness that differs from his own.
"""

from __future__ import annotations

from collections import deque
from statistics import median

FIRST_WORDS = 4  # the capture is built again, which nobody notices
LOST_WORDS = 8  # and when that did not help, he is told
AFTER_S = 1.5  # for the new capture to deliver sound
AGAIN_S = 15.0
HIM_WORDS, HIM_S = 12, 25.0  # with headphones: he spoke, and nobody has answered for so long
TELL_HIM_S = 45.0


class Watch:
    def __init__(self) -> None:
        self.lost = False
        self._silent_from: float | None = None
        self._heard = False  # the client, through the Mac
        self._echo: deque[int] = deque(maxlen=20)  # loudness of the client in the microphone
        self._own: deque[int] = deque(maxlen=20)
        self._words: dict[int, int] = {}  # per segment, since the Mac is silent
        self._tried_at = float("-inf")

    def heard_them(self) -> None:
        self._heard = True

    def level(self, db: int, echo: bool) -> None:
        if self._silent_from is None:
            (self._echo if echo else self._own).append(db)

    def silent(self, on: bool, now: float) -> None:
        self._silent_from = now if on else None
        self.lost = False
        self._words.clear()

    def reconnected(self, now: float) -> None:
        self._tried_at = now

    def may_be_him(self, db: int) -> bool:
        """Whether this voice in the microphone is more likely his own."""
        if not self._heard:
            return False  # nothing is known yet
        if not self._echo:
            return True
        return bool(self._own) and abs(db - median(self._own)) < abs(db - median(self._echo))

    def spoken(self, seg: int, count: int, db: int, now: float) -> str:
        """Words in the microphone that are no echo: `reconnect`, `lost`, `silent` or nothing."""
        if self._silent_from is None or self.lost:
            return ""
        self._words[seg] = count
        total = sum(self._words.values())
        him = self.may_be_him(db)
        if him and now - self._silent_from < HIM_S:
            return ""
        if total >= (HIM_WORDS if him else FIRST_WORDS) and now - self._tried_at >= AGAIN_S:
            self._tried_at = now
            return "reconnect"
        if now - self._tried_at < AFTER_S:
            return ""
        if him:
            return "silent" if now - self._silent_from >= TELL_HIM_S else ""
        if total >= LOST_WORDS:
            self.lost = True
            return "lost"
        return ""
