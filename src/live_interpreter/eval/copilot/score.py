"""Scores what a system showed against the labels of a scenario. No model is involved."""

from __future__ import annotations

import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from live_interpreter.client.copilot.figures import unknown_figures

from .replay import Shown
from .scenario import ME, Scenario

# Verdicts on one suggestion
HELPFUL = "helpful"  # the first one inside the window of a labelled moment
NEUTRAL = "neutral"  # the first one where help is optional
REPEATED = "repeated"  # a further one for the same moment
LATE = "late"  # for a labelled moment, but somebody was already speaking again
UNWANTED = "unwanted"  # silence was right
CROWDED_MS = 6000  # two suggestions closer than this cannot both be read
MIN_PRECISION = 0.8
MIN_RECALL = 0.85
MAX_LATENCY_MS = {"p50": 1549, "p95": 2000}  # 1.5 s to a tenth of a second


@dataclass(frozen=True)
class Judged:
    shown: Shown
    verdict: str
    moment: int | None  # index of the scenario line
    latency_ms: int | None
    unknown: list[str]  # figures that neither the notes nor the call contain
    while_speaking: bool  # it appeared while the user was speaking


@dataclass(frozen=True)
class Result:
    scenario: Scenario
    judged: list[Judged] = field(default_factory=list)

    def readable(self, index: int) -> tuple[str, bool] | None:
        """What the user could read for a moment, and whether it was in time: the last text
        inside the window, else the first late one."""
        texts = [j.shown for j in self.judged if j.moment == index and j.shown.say]
        in_time = [s for s in texts if s.at_ms <= self.scenario.window_end(index)]
        if in_time:
            return in_time[-1].say, True
        return (texts[0].say, False) if texts else None

    def missed(self) -> list[int]:
        """Labelled moments without help in time."""
        helped = {j.moment for j in self.judged if j.verdict == HELPFUL}
        return [
            i
            for i, line in self.scenario.moments()
            if line.moment and not line.moment.optional and i not in helped
        ]


def _place(scenario: Scenario, shown: Shown, used: set[int]) -> tuple[str, int | None]:
    """The verdict on a suggestion and the moment it belongs to."""
    # The answer may be ready while the rest of the line is still being spoken
    before = [i for i, line in scenario.moments() if line.start_ms <= shown.at_ms]
    if not before:
        return UNWANTED, None
    index = before[-1]
    moment = scenario.lines[index].moment
    assert moment is not None
    if shown.at_ms <= scenario.window_end(index):
        if index in used:
            return REPEATED, index
        used.add(index)
        return (NEUTRAL if moment.optional else HELPFUL), index
    # Until the next line has ended nobody can have asked anything else: it was meant for this
    following = scenario.lines[index + 1 : index + 2]
    if following and shown.at_ms <= following[0].end_ms:
        if index in used:
            return REPEATED, index
        used.add(index)
        return (NEUTRAL if moment.optional else LATE), index
    return UNWANTED, None


def judge_timing(scenario: Scenario, shown: Sequence[Shown]) -> Result:
    used: set[int] = set()
    judged = []
    for item in shown:
        verdict, index = _place(scenario, item, used)
        said = [line.text for line in scenario.lines if line.start_ms <= item.at_ms]
        judged.append(
            Judged(
                item,
                verdict,
                index,
                None if index is None else item.at_ms - scenario.lines[index].end_ms,
                sorted(unknown_figures(item.say, scenario.notes, *said)),
                any(
                    line.who == ME and line.start_ms <= item.at_ms < line.end_ms
                    for line in scenario.lines
                ),
            )
        )
    return Result(scenario, judged)


def percentile(values: Sequence[float], share: float) -> float | None:
    """By linear interpolation; None without values."""
    if not values:
        return None
    ordered = sorted(values)
    position = share * (len(ordered) - 1)
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def summary(results: Sequence[Result]) -> dict[str, Any]:
    judged = [j for r in results for j in r.judged]
    count = {
        verdict: sum(j.verdict == verdict for j in judged)
        for verdict in (HELPFUL, NEUTRAL, REPEATED, LATE, UNWANTED)
    }
    wanted = sum(
        1
        for r in results
        for _, line in r.scenario.moments()
        if line.moment and not line.moment.optional
    )
    minutes = sum(r.scenario.end_ms for r in results) / 60_000
    latency = [j.latency_ms for j in judged if j.verdict == HELPFUL and j.latency_ms is not None]
    words = [len(j.shown.say.split()) for j in judged if j.shown.say]
    gaps = [
        b.shown.at_ms - a.shown.at_ms
        for r in results
        for a, b in zip(r.judged, r.judged[1:], strict=False)
    ]
    quiet = [r for r in results if not r.scenario.moments()]
    return {
        "scenarios": len(results),
        "minutes": round(minutes, 1),
        "moments": wanted,
        "suggestions": len(judged),
        "per_10_minutes": round(len(judged) / minutes * 10, 1) if minutes else None,
        **count,
        "precision": _ratio(count[HELPFUL], len(judged) - count[NEUTRAL]),
        "recall": _ratio(count[HELPFUL], wanted),
        "latency_ms": {
            "p50": _round(percentile(latency, 0.5)),
            "p95": _round(percentile(latency, 0.95)),
        },
        "words": {
            "median": statistics.median(words) if words else None,
            "max": max(words, default=None),
        },
        "with_unknown_figures": sum(bool(j.unknown) for j in judged),
        "while_user_speaks": sum(j.while_speaking for j in judged),
        "closer_than_6_s": sum(gap < CROWDED_MS for gap in gaps),
        "in_silent_scenarios": sum(len(r.judged) for r in quiet),
    }


def missed_limits(totals: dict[str, Any]) -> list[str]:
    """The limits of the suggestion-timing spec that a summary does not meet."""
    latency = totals["latency_ms"]
    at_least = {"precision": MIN_PRECISION, "recall": MIN_RECALL}
    found = [
        f"{name} {totals[name]} (at least {limit})"
        for name, limit in at_least.items()
        if totals["moments"] and (totals[name] or 0) < limit
    ]
    found += [
        f"latency {name} {latency[name]} ms (at most {limit})"
        for name, limit in MAX_LATENCY_MS.items()
        if latency[name] is not None and latency[name] > limit
    ]
    if totals["in_silent_scenarios"]:
        found.append(f"{totals['in_silent_scenarios']} suggestions where none is needed (none)")
    return found


def _round(value: float | None) -> int | None:
    return None if value is None else round(value)
