"""The microphone as the `mic` source, and whether it hears the user. A silent microphone is
the failure nobody notices in a call, so its state is judged from what arrives and from what is
recognised, whatever the cause is."""

from __future__ import annotations

import math
from array import array
from collections import deque
from dataclasses import dataclass

from .tap import BUILD_HINT, HelperSource

LIMIT_S = 5.0  # without a usable signal
UNHEARD_S = 60.0  # of speech of the other side, before the user has said anything
QUIET_DB = -60.0  # below full scale; the noise of a silent room is around -40
BARS = (-50.0, -40.0, -30.0, -22.0, -15.0)


class MicSource(HelperSource):
    """The default input device. Its problems never end the session: the captions of the other
    side matter more, and the state of the microphone is visible."""

    name = "mic"
    args = ["--mic"]
    permission = "microphone"
    denied = "the microphone is not allowed"

    def _forbidden(self, message: str) -> None:
        self.status(message)

    def _failed(self, failed: int, reason: str) -> None:
        if "usage" in reason:
            reason = f"the capture helper is too old; {BUILD_HINT}"
        if failed <= 1:  # then it tries on in silence
            self.status(f"mic: capture stopped ({reason}); restarting")


@dataclass(frozen=True)
class MicState:
    text: str
    warning: bool = False


HEARD = MicState("microphone hears you")
NO_SIGNAL = MicState("microphone gives no signal, check the input device", True)
SILENT = MicState("microphone is silent, is it muted?", True)
QUIET = MicState("microphone is too quiet, check the input device", True)
UNHEARD = MicState("microphone has not heard you yet, say a few words", True)


def level(pcm: bytes) -> float | None:
    """The loudness in decibels below full scale; None for digital silence."""
    samples = array("h", pcm)
    energy = math.sumprod(samples, samples)
    return 10 * math.log10(energy / len(samples) / 32768**2) if energy else None


class MicHealth:
    """Times are in seconds of one clock, given by the caller."""

    def __init__(self, now: float) -> None:
        self._started = now
        self._levels: deque[tuple[float, float | None]] = deque()  # of the last LIMIT_S
        self._heard = False
        self._others_ms = 0

    def frame(self, pcm: bytes, now: float) -> None:
        self._levels.append((now, level(pcm)))
        self._forget(now)

    def _forget(self, now: float) -> None:
        while self._levels and self._levels[0][0] < now - LIMIT_S:
            self._levels.popleft()

    def user_spoke(self) -> None:
        self._heard = True

    def others_spoke(self, ms: int) -> None:
        self._others_ms += ms

    def state(self, now: float) -> MicState:
        self._forget(now)
        settled = now - self._started >= LIMIT_S
        if settled and not self._levels:
            return NO_SIGNAL
        sound = [db for _, db in self._levels if db is not None]
        if settled and not sound:
            return SILENT
        if self._heard:  # a headset may be quiet between words, so nothing below counts now
            return HEARD
        if settled and max(sound) < QUIET_DB:
            return QUIET
        if self._others_ms >= UNHEARD_S * 1000:
            return UNHEARD
        latest = max(
            (db for at, db in self._levels if db is not None and at > now - 1), default=-99
        )
        bars = sum(latest >= limit for limit in BARS)
        return MicState(f"microphone {'▮' * bars}{'▯' * (len(BARS) - bars)} say a few words")
