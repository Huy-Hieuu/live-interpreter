"""The interface every audio source implements."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol

from live_interpreter.protocol import BYTES_PER_SAMPLE, SAMPLE_RATE

FRAME_MS = 100
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000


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


class AudioSource(Protocol):
    name: str
    """The source label: `system`, `app`, `mic` or `file`."""

    def frames(self) -> AsyncIterator[Frame]:
        """Frames in timeline order until the source ends or is stopped."""
        ...

    def stop(self) -> None:
        """End the frames iterator after the frame being delivered."""
        ...
