"""LocalAgreement-2: turns any batch decoder into a streaming transcriber.

The open utterance is decoded again every step; words on which two consecutive decodes agree
are confirmed and never change. The unconfirmed rest is the tentative tail.
"""

from __future__ import annotations

import numpy as np

from live_interpreter.engine.ports import Decoder, FloatAudio, Hypothesis, Word
from live_interpreter.protocol import SAMPLE_RATE

SAMPLES_PER_MS = SAMPLE_RATE // 1000
TRIM_MS = 10_000  # longer windows are cut at the last confirmed word
FORCE_MS = 12_000  # finish the window like an utterance if agreement cannot move it forward
OVERLAP_MS = 100  # timestamp jitter allowed when skipping words already confirmed
# A re-decoded last confirmed word can start this far past the boundary; a speaker's own
# immediate repetition of that word within it is dropped too.
REPEAT_MS = 320
PROMPT_CHARS = 200
# Phrases Whisper invents on silence and music; dropped wherever they appear.
HALLUCINATIONS = [
    phrase.split()
    for phrase in (
        "thank you for watching",
        "thanks for watching",
        "please subscribe",
        "like and subscribe",
        "subscribe to my channel",
        "subtitles by the amara org community",
        "transcribed by",
        "see you in the next video",
    )
]


def _norm(text: str) -> str:
    return "".join(c for c in text.lower() if c.isalnum())


def drop_hallucinations(words: list[Word]) -> list[Word]:
    """Drop known invented phrases and words without letters or digits (music symbols)."""
    norms = [_norm(w.text) for w in words]
    keep = [bool(n) for n in norms]
    for phrase in HALLUCINATIONS:
        for i in range(len(words) - len(phrase) + 1):
            if norms[i : i + len(phrase)] == phrase:
                keep[i : i + len(phrase)] = [False] * len(phrase)
    return [w for w, k in zip(words, keep, strict=True) if k]


class LocalAgreementTranscriber:
    def __init__(self, decode: Decoder, step_ms: int) -> None:
        if not 1 <= step_ms <= 2500:
            raise ValueError("step_ms must be between 1 and 2500")
        self.decode = decode
        self.step = step_ms * SAMPLES_PER_MS
        self.prompt = ""  # recent confirmed text; carried across utterances of the stream
        self._reset()

    def _reset(self) -> None:
        self.chunks: list[FloatAudio] = []  # the window, from window_start to the utterance end
        self.window_start = 0  # samples from the utterance start
        self.length = 0  # samples in the utterance
        self.undecoded = 0
        self.confirmed_end = 0  # ms, end of the last confirmed word
        self.last_confirmed = ""
        self.previous: list[Word] = []  # the latest decode after the confirmed words
        # The decode at the latest pause. It is only shown: a full stop that recognition puts at
        # a short pause must not take part in the agreement and close the sentence.
        self.at_pause: list[Word] | None = None
        self.paused_at = 0  # samples, end of the audio of that decode
        self.confirmed: list[Word] = []  # confirmed since the last poll

    def window_ms(self) -> int:
        return (self.length - self.window_start) // SAMPLES_PER_MS

    def push(self, audio: FloatAudio) -> None:
        cursor = 0
        while cursor < len(audio):
            take = min(len(audio) - cursor, self.step - self.undecoded)
            self.chunks.append(audio[cursor : cursor + take])
            self.length += take
            self.undecoded += take
            cursor += take
            if self.undecoded == self.step:
                self._step()

    def _confirm(self, words: list[Word]) -> None:
        if not words:
            return
        self.confirmed += words
        self.confirmed_end = words[-1].end_ms
        self.last_confirmed = _norm(words[-1].text)
        text = " ".join(w.text.strip() for w in words)
        self.prompt = f"{self.prompt} {text}".strip()[-PROMPT_CHARS:]

    def _trim(self, end_ms: int) -> None:
        cut = min(end_ms * SAMPLES_PER_MS, self.length) - self.window_start
        if cut <= 0:
            return
        window = self._window()
        self.chunks = [window[cut:]]
        self.window_start += cut

    def _window(self) -> FloatAudio:
        return self.chunks[0] if len(self.chunks) == 1 else np.concatenate(self.chunks)

    def _decode(self) -> list[Word]:
        if self.length == self.window_start:
            return []
        window = self._window()
        self.chunks = [window]
        base = self.window_start // SAMPLES_PER_MS
        end = self.length // SAMPLES_PER_MS
        words = []
        last_end = self.confirmed_end
        for word in drop_hallucinations(self.decode(window, self.prompt)):
            start_ms = base + word.start_ms
            end_ms = min(end, base + word.end_ms)
            if start_ms < self.confirmed_end - OVERLAP_MS or end_ms <= last_end:
                continue
            # A retry can shift the last confirmed word past the boundary.
            if (
                not words
                and start_ms < self.confirmed_end + REPEAT_MS
                and _norm(word.text) == self.last_confirmed
            ):
                continue
            words.append(Word(word.text, max(last_end, start_ms), end_ms))
            last_end = end_ms
        return words

    def _step(self) -> None:
        self.undecoded = 0
        self.at_pause = None
        words = self._decode()
        agreed = 0
        for old, new in zip(self.previous, words, strict=False):
            if _norm(old.text) != _norm(new.text):
                break
            agreed += 1
        self._confirm(words[:agreed])
        self.previous = words[agreed:]
        if self.window_ms() > TRIM_MS:
            self._trim(self.confirmed_end)
        if self.window_ms() > FORCE_MS:
            # With no unconfirmed word the window held no speech; drop it whole.
            end = self.previous[-1].end_ms if self.previous else self.length // SAMPLES_PER_MS
            self._confirm(self.previous)
            self.previous = []
            self._trim(end)

    def _hypothesis(self, tentative: list[Word], settled_ms: int) -> Hypothesis:
        confirmed, self.confirmed = self.confirmed, []
        return Hypothesis(confirmed, tentative, settled_ms)

    def poll(self) -> Hypothesis:
        settled = max(self.confirmed_end, self.window_start // SAMPLES_PER_MS)
        shown = self.previous if self.at_pause is None else self.at_pause
        return self._hypothesis(list(shown), settled)

    def pause(self) -> Hypothesis:
        if self.undecoded:
            self.at_pause = self._decode()
            self.paused_at = self.length
        return self.poll()

    def end_utterance(self) -> Hypothesis:
        if self.at_pause is not None and self.paused_at == self.length:
            self._confirm(self.at_pause)
        else:
            self._confirm(self._decode() if self.undecoded else self.previous)
        hypothesis = self._hypothesis([], self.length // SAMPLES_PER_MS)
        self._reset()
        return hypothesis


class LocalAgreement:
    """A loaded decoder shared by all streams; each stream gets its own policy state."""

    def __init__(self, decode: Decoder, step_ms: int) -> None:
        self.decode = decode
        self.step_ms = step_ms

    def new_stream(self) -> LocalAgreementTranscriber:
        return LocalAgreementTranscriber(self.decode, self.step_ms)
