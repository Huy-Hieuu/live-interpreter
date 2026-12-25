"""Deterministic fake models for tests.

Recognition: one numbered word per 400 ms of sound, a full stop after every eighth word.
The word's letter comes from the loudness of its sound, so different audio gives different text.
Translation: the text reversed, so a test can check it.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from live_interpreter.engine.ports import FloatAudio, Hypothesis, OnText, SegmentPair, Word

BLOCK = 160  # 10 ms; audio is judged block by block, so chunk sizes do not matter
BLOCK_MS = 10
WORD_BLOCKS = 40  # 400 ms of sound per word
MIN_WORD_BLOCKS = 20  # a shorter run of sound before silence is noise
WORDS_PER_SENTENCE = 8
THRESHOLD = 0.01  # about -40 dBFS


class FakeTranscriber:
    def __init__(self, delay_s: float) -> None:
        self.delay_s = delay_s
        self.words = 0  # words in this stream, for numbering
        self.leftover = np.zeros(0, dtype=np.float32)
        self.blocks = 0  # whole blocks seen in this utterance
        self.run_start: int | None = None  # first block of the current run of sound
        self.run_letter = ""
        self.confirmed: list[Word] = []

    def _confirm(self, end_block: int) -> None:
        assert self.run_start is not None
        self.words += 1
        dot = "." if self.words % WORDS_PER_SENTENCE == 0 else ""
        text = f"{self.run_letter}{self.words}{dot}"
        self.confirmed.append(Word(text, self.run_start * BLOCK_MS, end_block * BLOCK_MS))
        self.run_start = None

    def _end_run(self) -> None:
        if self.run_start is not None and self.blocks - self.run_start >= MIN_WORD_BLOCKS:
            self._confirm(self.blocks)
        self.run_start = None

    def push(self, audio: FloatAudio) -> None:
        if self.delay_s:
            time.sleep(self.delay_s)  # simulates a slow model
        samples = np.concatenate([self.leftover, audio])
        whole = len(samples) // BLOCK * BLOCK
        self.leftover = samples[whole:]
        peaks = np.abs(samples[:whole]).reshape(-1, BLOCK).max(axis=1, initial=0.0)
        for peak in peaks.tolist():
            if peak < THRESHOLD:
                self._end_run()
            else:
                if self.run_start is None:
                    self.run_start = self.blocks
                    self.run_letter = chr(ord("a") + min(25, int(peak * 26)))
                if self.blocks + 1 - self.run_start == WORD_BLOCKS:
                    self._confirm(self.blocks + 1)
            self.blocks += 1

    def poll(self) -> Hypothesis:
        confirmed, self.confirmed = self.confirmed, []
        if self.run_start is None:
            return Hypothesis(confirmed, [], self.blocks * BLOCK_MS)
        tentative = Word(
            f"{self.run_letter}{self.words + 1}", self.run_start * BLOCK_MS, self.blocks * BLOCK_MS
        )
        return Hypothesis(confirmed, [tentative], self.run_start * BLOCK_MS)

    def pause(self) -> Hypothesis:
        return self.poll()

    def end_utterance(self) -> Hypothesis:
        self._end_run()
        length_ms = (self.blocks * BLOCK + len(self.leftover)) * 1000 // 16000
        confirmed, self.confirmed = self.confirmed, []
        self.blocks = 0
        self.leftover = np.zeros(0, dtype=np.float32)
        return Hypothesis(confirmed, [], length_ms)


class FakeModel:
    def __init__(self, options: Mapping[str, Any]) -> None:
        # `load_ms` simulates a slow model load, `delay_ms` a slow model per call.
        time.sleep(options.get("load_ms", 0) / 1000)
        self.delay_s = options.get("delay_ms", 0) / 1000

    def new_stream(self) -> FakeTranscriber:
        return FakeTranscriber(self.delay_s)


class FakeTranslator:
    def __init__(self, options: Mapping[str, Any]) -> None:
        self.delay_s = options.get("delay_ms", 0) / 1000

    async def translate(
        self, text: str, context: Sequence[SegmentPair], on_text: OnText | None = None
    ) -> str:
        await asyncio.sleep(self.delay_s)
        return text[::-1]

    async def available(self) -> bool:
        return True


def load_transcriber(options: Mapping[str, Any]) -> FakeModel:
    return FakeModel(options)


def load_translator(options: Mapping[str, Any]) -> FakeTranslator:
    return FakeTranslator(options)
