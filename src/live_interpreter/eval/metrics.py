"""Accuracy and latency from protocol events with known speech positions."""

from __future__ import annotations

from bisect import bisect_left
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import jiwer
import numpy as np
import sacrebleu

from live_interpreter.protocol import Activity, Final, Partial, Translation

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
    vietnamese: str = ""  # reference translation


@dataclass(frozen=True)
class Received:
    event: Partial | Final | Translation | Activity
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


def chrf(references: Sequence[str], hypotheses: Sequence[str]) -> float:
    return round(sacrebleu.corpus_chrf(list(hypotheses), [list(references)]).score, 2)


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


def sent_at(sent: Sequence[Sent], position_ms: int) -> float:
    return sent[min(bisect_left([s.end_ms for s in sent], position_ms), len(sent) - 1)].at


def score(
    utterances: Sequence[Utterance],
    received: Sequence[Received],
    sent: Sequence[Sent] | None,
    shown: dict[int, float] | None = None,
) -> dict[str, Any]:
    """Metrics of one replay; `sent` is None when the pace was not real time, and `shown`
    holds when the caption of each segment became visible, for replays through the client."""
    finals: list[list[tuple[Final, float]]] = [[] for _ in utterances]
    first_text: list[float | None] = [None] * len(utterances)
    nonspeech = []
    pauses: list[tuple[int, float]] = []
    translations: dict[int, tuple[Translation, float]] = {}
    for item in received:
        if isinstance(item.event, Translation):
            translations[item.event.seg] = (item.event, item.at)
            continue
        if isinstance(item.event, Activity):
            if not item.event.speaking:
                pauses.append((item.event.at_ms, item.at))
            continue
        index = _utterance_of(item.event, utterances)
        if index is None:
            if isinstance(item.event, Final):
                nonspeech.append(item.event)
            continue
        if first_text[index] is None:
            first_text[index] = item.at
        if isinstance(item.event, Final):
            finals[index].append((item.event, item.at))

    hypotheses = [" ".join(f.text for f, _ in matched) for matched in finals]
    timed = [
        abs(matched[0][0].start_ms - u.start_ms) <= TOLERANCE_MS
        and abs(matched[-1][0].end_ms - u.end_ms) <= TOLERANCE_MS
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
        "pause_ms": None,  # from the end of an utterance until the engine says that it ended
        "chrf": None,  # None when the engine has no translation model
        "translation_ms": None,
        "failed_translations": None,
        "caption_ms": None,
        "details": [
            {"start_ms": u.start_ms, "end_ms": u.end_ms, "reference": u.text, "hypothesis": h}
            for u, h in zip(utterances, hypotheses, strict=True)
        ],
    }
    if translations:
        _score_translations(report, utterances, finals, translations, bool(sent))
    if sent:
        first = [
            1000 * (at - sent_at(sent, u.start_ms))
            for u, at in zip(utterances, first_text, strict=True)
            if at is not None
        ]
        final = [
            1000 * (matched[-1][1] - sent_at(sent, u.end_ms))
            for u, matched in zip(utterances, finals, strict=True)
            if matched
        ]
        report["first_partial_ms"] = percentiles(first)
        report["final_ms"] = percentiles(final)
        report["pause_ms"] = percentiles(
            [
                1000 * (at - sent_at(sent, u.end_ms))
                for u in utterances
                for position, at in pauses
                if abs(position - u.end_ms) <= TOLERANCE_MS
            ]
        )
        if shown is not None:
            # an utterance's caption is complete when the caption of its last segment shows
            captions = [
                1000 * (max(shown[f.seg] for f, _ in matched) - sent_at(sent, u.end_ms))
                for u, matched in zip(utterances, finals, strict=True)
                if matched and all(f.seg in shown for f, _ in matched)
            ]
            report["caption_ms"] = percentiles(captions)
    return report


def _score_translations(
    report: dict[str, Any],
    utterances: Sequence[Utterance],
    finals: Sequence[Sequence[tuple[Final, float]]],
    translations: dict[int, tuple[Translation, float]],
    realtime: bool,
) -> None:
    """chrF of the joined translations of each utterance, and the time from each final to
    its translation (at real time only, as a backlog would inflate it)."""
    hypotheses, waits = [], []
    for matched in finals:
        texts = []
        for final, final_at in matched:
            translation, at = translations.get(final.seg, (None, 0.0))
            if translation and translation.text:
                texts.append(translation.text)
                waits.append(1000 * (at - final_at))
        hypotheses.append(" ".join(texts))
    report["chrf"] = chrf([u.vietnamese for u in utterances], hypotheses)
    report["failed_translations"] = sum(1 for t, _ in translations.values() if t.error)
    report["translation_ms"] = percentiles(waits) if realtime else None
    for detail, hypothesis, u in zip(report["details"], hypotheses, utterances, strict=True):
        detail["vietnamese"] = u.vietnamese
        detail["translation"] = hypothesis
