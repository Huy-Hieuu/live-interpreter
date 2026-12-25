"""Turns a scenario into the events an engine would send, with their arrival times.

The timing follows the `mac` profile: a decode every second, words confirmed when two decodes
agree, segments closed by the engine's own segmenter, and a pause of 600 ms.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from live_interpreter.engine.pipeline.segmenter import Segment, Segmenter, join
from live_interpreter.engine.ports import Word
from live_interpreter.protocol import Final, Message, Partial

from .scenario import ME, THEM, Scenario

SOURCES = {THEM: "system", ME: "mic"}
STEP_MS = 1000
DECODE_MS = 200  # measured: 95 to 285 ms for windows of 2 to 12 s
PAUSE_MS = 600
ECHO_DELAY_MS = 80
ECHO_LOSS = 9  # through loudspeakers every ninth word is lost


@dataclass(frozen=True)
class Arrival:
    at_ms: int
    source: str
    msg: Message


def _words(text: str, start_ms: int, end_ms: int) -> list[Word]:
    per_char = (end_ms - start_ms) / max(1, len(text))
    words, position = [], 0
    for token in text.split():
        position = text.index(token, position)
        begin = start_ms + position * per_char
        position += len(token)
        words.append(Word(token, round(begin), round(start_ms + position * per_char)))
    return words


def _utterances(words: Iterable[Word]) -> list[list[Word]]:
    found: list[list[Word]] = []
    for word in words:
        if found and word.start_ms - found[-1][-1].end_ms < PAUSE_MS:
            found[-1].append(word)
        else:
            found.append([word])
    return found


def _stream(source: str, words: Iterable[Word]) -> list[Arrival]:
    arrivals: list[Arrival] = []
    segmenter = Segmenter()
    seg = 0

    def close(at_ms: int, segments: list[Segment]) -> None:
        nonlocal seg
        for part in segments:
            seg += 1
            msg = Final(
                seg=seg,
                start_ms=part.start_ms,
                end_ms=part.end_ms,
                text=part.text,
                committed_ms=part.end_ms,
            )
            arrivals.append(Arrival(at_ms, source, msg))

    for utterance in _utterances(words):
        begin, end = utterance[0].start_ms, utterance[-1].end_ms
        confirmed = heard = 0
        for step in range(begin + STEP_MS, end + PAUSE_MS, STEP_MS):
            before, heard = heard, sum(word.end_ms <= step for word in utterance)
            at_ms = step + DECODE_MS
            close(at_ms, segmenter.add(utterance[confirmed:before]))
            confirmed = max(confirmed, before)
            open_words = segmenter.words + utterance[confirmed:heard]
            if open_words:
                msg = Partial(
                    seg=seg + 1,
                    start_ms=open_words[0].start_ms,
                    end_ms=open_words[-1].end_ms,
                    text=join(open_words),
                    stable=len(segmenter.stable_text()),
                )
                arrivals.append(Arrival(at_ms, source, msg))
        at_ms = end + PAUSE_MS + DECODE_MS
        close(at_ms, segmenter.add(utterance[confirmed:]))
        if last := segmenter.flush():
            close(at_ms, [last])
    return arrivals


def arrivals(scenario: Scenario) -> list[Arrival]:
    """All events of both sides in order of arrival; segment numbers are unique."""
    sides: dict[str, list[Word]] = {THEM: [], ME: []}
    for line in scenario.lines:
        sides[line.who] += _words(line.heard, line.start_ms, line.end_ms)
    if scenario.loudspeakers:
        echo = [
            Word(word.text, word.start_ms + ECHO_DELAY_MS, word.end_ms + ECHO_DELAY_MS)
            for number, word in enumerate(sides[THEM], 1)
            if number % ECHO_LOSS
        ]
        sides[ME] = sorted(sides[ME] + echo, key=lambda word: word.start_ms)
    events = [a for who, words in sides.items() for a in _stream(SOURCES[who], words)]
    return sorted(events, key=lambda a: a.at_ms)
