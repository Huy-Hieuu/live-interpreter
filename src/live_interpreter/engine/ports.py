"""The two model ports of the engine: streaming recognition and translation.

Adapters implement these; the rest of the engine depends only on them.
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

type FloatAudio = npt.NDArray[np.float32]  # 16 kHz mono samples in [-1, 1]


@dataclass(frozen=True)
class Word:
    """A recognised word; times in ms from the start of the current utterance."""

    text: str
    start_ms: int
    end_ms: int


type Decoder = Callable[[FloatAudio, str], list[Word]]
"""Batch recognition of one audio window with a text prompt; word times from the window start."""


@dataclass(frozen=True)
class Hypothesis:
    confirmed: Sequence[Word]
    """Words confirmed since the previous call; confirmed words never change."""
    tentative: Sequence[Word]
    """The current unconfirmed tail; replaces the previous one."""
    settled_ms: int
    """All utterance audio before this is in confirmed words or contains no speech."""


class Transcriber(Protocol):
    """Streaming recognition for one stream. One instance per stream."""

    def push(self, audio: FloatAudio) -> None:
        """Add audio of the open utterance."""
        ...

    def poll(self) -> Hypothesis:
        """Newly confirmed words and the tentative tail."""
        ...

    def pause(self) -> Hypothesis:
        """Recognise all audio so far at once: the speaker pauses, and may go on. What is
        confirmed later is the same as without this call."""
        ...

    def end_utterance(self) -> Hypothesis:
        """Confirm everything and reset; the next push starts a new utterance at 0 ms."""
        ...


class TranscriberModel(Protocol):
    """A loaded recognition model, shared by all streams of the engine."""

    def new_stream(self) -> Transcriber: ...


@dataclass(frozen=True)
class SegmentPair:
    source: str
    target: str


type OnText = Callable[[str], Coroutine[Any, Any, None]]
# Extra time to finish a translation whose first words came within the time limit. Short,
# because the next segments wait for it and their own limits keep running.
FINISH_S = 1.0


class TranslatorUnavailable(Exception):
    """The translation server cannot be reached."""


class Translator(Protocol):
    async def translate(
        self, text: str, context: Sequence[SegmentPair], on_text: OnText | None = None
    ) -> str:
        """Translate one segment, given earlier pairs as context. Raises on failure,
        `TranslatorUnavailable` when the server cannot be reached. An adapter that gets the
        answer in pieces passes each new piece to `on_text` before it returns the whole."""
        ...

    async def available(self) -> bool:
        """Whether the translation server answers now."""
        ...
