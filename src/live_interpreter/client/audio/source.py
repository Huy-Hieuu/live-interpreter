"""The interface every audio source implements."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Protocol

from live_interpreter.protocol import BYTES_PER_SAMPLE, SAMPLE_RATE

FRAME_MS = 100
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000
FRAME_BYTES = FRAME_SAMPLES * BYTES_PER_SAMPLE


class AudioError(Exception):
    """A source cannot deliver audio; the message tells the user what to do."""


@dataclass(frozen=True)
class Frame:
    """Up to 100 ms of 16 kHz mono 16-bit little-endian PCM."""

    source: str
    position_ms: int
    """Start of the frame on the session timeline, which starts at 0 with the session."""
    pcm: bytes

    @property
    def end_ms(self) -> int:
        return self.position_ms + len(self.pcm) // BYTES_PER_SAMPLE * 1000 // SAMPLE_RATE


class SessionClock:
    """The session timeline of live sources: milliseconds since the first source started."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self.started: float | None = None

    def now_ms(self) -> int:
        now = self.clock()
        if self.started is None:
            self.started = now
        return round((now - self.started) * 1000)


class Chunker:
    """Cuts PCM chunks of any size into frames that start `offset_ms` into the timeline."""

    def __init__(self, source: str, offset_ms: int) -> None:
        self.source = source
        self.offset_ms = offset_ms
        self.samples = 0
        self.pending = b""

    def _frame(self, pcm: bytes) -> Frame:
        frame = Frame(self.source, self.offset_ms + self.samples * 1000 // SAMPLE_RATE, pcm)
        self.samples += len(pcm) // BYTES_PER_SAMPLE
        return frame

    def add(self, pcm: bytes) -> list[Frame]:
        self.pending += pcm
        whole = len(self.pending) // FRAME_BYTES * FRAME_BYTES
        pcm, self.pending = self.pending[:whole], self.pending[whole:]
        return [self._frame(pcm[i : i + FRAME_BYTES]) for i in range(0, whole, FRAME_BYTES)]

    def rest(self) -> list[Frame]:
        """The last partial frame, whole samples only."""
        pcm = self.pending[: len(self.pending) // BYTES_PER_SAMPLE * BYTES_PER_SAMPLE]
        self.pending = b""
        return [self._frame(pcm)] if pcm else []


class AudioSource(Protocol):
    name: str
    """The source label: `system`, `app`, `mic` or `file`."""

    def frames(self) -> AsyncIterator[Frame]:
        """Frames in timeline order until the source ends or is stopped."""
        ...

    def stop(self) -> None:
        """End the frames iterator after the frame being delivered."""
        ...
