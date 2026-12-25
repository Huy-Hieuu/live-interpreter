"""Turns a scenario into the events an engine would send, with their arrival times.

The timing follows the `mac` profile: a decode every second, words confirmed when two decodes
agree, segments closed by the engine's own segmenter, and an activity event at every pause. A
speaker takes a short breath between two sentences, which the scenarios do not write down.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from itertools import pairwise

from live_interpreter.engine.pipeline.segmenter import Segment, Segmenter, join
from live_interpreter.engine.ports import Word
from live_interpreter.protocol import Activity, Final, Message, Partial

from .scenario import ME, THEM, Scenario

SOURCES = {THEM: "system", ME: "mic"}
STEP_MS = 1000
DECODE_MS = 200  # measured: 95 to 285 ms for windows of 2 to 12 s
PAUSE_MS = 600  # closes the segment; its text is known since the short pause
HEARD_PAUSE_MS = 480  # measured: 430 and 520 from the end of speech to the event of the pause
BREATH_MS = 300  # between two sentences of one speaker
HEARD_AGAIN_MS = 150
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

    def activity(at_ms: int, position_ms: int, speaking: bool) -> None:
        msg = Activity(speaking=speaking, at_ms=position_ms)
        arrivals.append(Arrival(at_ms, source, msg))

    def show(at_ms: int, open_words: list[Word]) -> None:
        if open_words:
            msg = Partial(
                seg=seg + 1,
                start_ms=open_words[0].start_ms,
                end_ms=open_words[-1].end_ms,
                text=join(open_words),
                stable=len(segmenter.stable_text()),
            )
            arrivals.append(Arrival(at_ms, source, msg))

    for utterance in _utterances(words):
        begin, end = utterance[0].start_ms, utterance[-1].end_ms
        activity(begin + HEARD_AGAIN_MS, begin, True)
        # (time, whether it is a pause): the engine works through both in order
        events = [(step + DECODE_MS, False) for step in range(begin + STEP_MS, end, STEP_MS)]
        pauses = {
            word.end_ms + HEARD_PAUSE_MS: word.end_ms
            for word, following in pairwise(utterance)
            if word.text.endswith((".", "?", "!"))
        } | {end + HEARD_PAUSE_MS: end}
        confirmed = heard = 0
        for at_ms, pause in sorted([*events, *((at, True) for at in pauses)]):
            if pause:
                stopped = pauses[at_ms]
                show(
                    at_ms,
                    segmenter.words + [w for w in utterance[confirmed:] if w.end_ms <= stopped],
                )
                activity(at_ms, stopped, False)
                if stopped != end:
                    again = stopped + BREATH_MS
                    activity(max(at_ms, again + HEARD_AGAIN_MS), again, True)
                continue
            before, heard = heard, sum(w.end_ms <= at_ms - DECODE_MS for w in utterance)
            close(at_ms, segmenter.add(utterance[confirmed:before]))
            confirmed = max(confirmed, before)
            show(at_ms, segmenter.words + utterance[confirmed:heard])
        close(end + PAUSE_MS, segmenter.add(utterance[confirmed:]))
        if last := segmenter.flush():
            close(end + PAUSE_MS, [last])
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
