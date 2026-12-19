"""Accuracy and latency from protocol events with known speech positions."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import jiwer
import numpy as np

from live_interpreter.protocol import Final, Partial

TOLERANCE_MS = 500
NORMALISE = jiwer.Compose(
    [
        jiwer.ToLowerCase(),
        jiwer.ExpandCommonEnglishContractions(),
        jiwer.SubstituteRegexes({r"[-/]": " "}),
        jiwer.RemovePunctuation(),
        jiwer.RemoveMultipleSpaces(),
        jiwer.Strip(),
        jiwer.ReduceToListOfListOfWords(),
    ]
)


@dataclass(frozen=True)
class Utterance:
    start_ms: int
    end_ms: int
    text: str


@dataclass(frozen=True)
class Received:
    event: Partial | Final
    at: float  # arrival time, time.monotonic()


@dataclass(frozen=True)
class Sent:
    end_ms: int  # stream position after this chunk
    at: float


def word_error_rate(references: Sequence[str], hypotheses: Sequence[str]) -> float:
    return jiwer.wer(
        list(references),
        list(hypotheses),
        reference_transform=NORMALISE,
        hypothesis_transform=NORMALISE,
    )


def percentiles(values: Sequence[float]) -> dict[str, int] | None:
    if not values:
        return None
    p50, p95 = np.percentile(values, [50, 95])
    return {"p50": round(p50), "p95": round(p95)}


def _overlap(event: Partial | Final, start_ms: int, end_ms: int) -> int:
    return min(event.end_ms, end_ms) - max(event.start_ms, start_ms)


def _utterance_of(event: Partial | Final, utterances: Sequence[Utterance]) -> int | None:
    """The utterance an event overlaps most, allowing the time tolerance at both ends."""
    best, index = 0, None
    for i, u in enumerate(utterances):
        overlap = _overlap(event, u.start_ms - TOLERANCE_MS, u.end_ms + TOLERANCE_MS)
        if overlap > best:
            best, index = overlap, i
    return index


def _sent_at(sent: Sequence[Sent], position_ms: int) -> float:
    return sent[min(bisect_left([s.end_ms for s in sent], position_ms), len(sent) - 1)].at


def score(
    utterances: Sequence[Utterance],
    received: Sequence[Received],
    sent: Sequence[Sent] | None,
) -> dict[str, Any]:
    """Metrics of one replay; `sent` is None when the pace was not real time."""
    finals: list[list[Received]] = [[] for _ in utterances]
    first_text: list[float | None] = [None] * len(utterances)
    nonspeech = []
    for item in received:
        index = _utterance_of(item.event, utterances)
        if index is None:
            if isinstance(item.event, Final):
                nonspeech.append(item.event)
            continue
        if first_text[index] is None:
            first_text[index] = item.at
        if isinstance(item.event, Final):
            finals[index].append(item)

    hypotheses = [" ".join(f.event.text for f in matched) for matched in finals]
    timed = [
        abs(matched[0].event.start_ms - u.start_ms) <= TOLERANCE_MS
        and abs(matched[-1].event.end_ms - u.end_ms) <= TOLERANCE_MS
        for u, matched in zip(utterances, finals, strict=True)
        if matched
    ]
    report: dict[str, Any] = {
        "utterances": len(utterances),
        "wer": round(word_error_rate([u.text for u in utterances], hypotheses), 4),
        "time_accuracy": round(sum(timed) / len(utterances), 4),
        "nonspeech_segments": len(nonspeech),
        "first_partial_ms": None,
        "final_ms": None,
        "details": [
            {"start_ms": u.start_ms, "end_ms": u.end_ms, "reference": u.text, "hypothesis": h}
            for u, h in zip(utterances, hypotheses, strict=True)
        ],
    }
    if sent:
        first = [
            1000 * (at - _sent_at(sent, u.start_ms))
            for u, at in zip(utterances, first_text, strict=True)
            if at is not None
        ]
        final = [
            1000 * (matched[-1].at - _sent_at(sent, u.end_ms))
            for u, matched in zip(utterances, finals, strict=True)
            if matched
        ]
        report["first_partial_ms"] = percentiles(first)
        report["final_ms"] = percentiles(final)
    return report
