"""Invented meetings with labels: the moments where help is wanted, and silence elsewhere.

A scenario is a TOML file. Its lines are spoken one after the other; a line that ends a
moment says what a useful suggestion has to cover. Every other line expects silence.
"""

from __future__ import annotations

import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).parent / "scenarios"
DEV, HELD_OUT = "dev", "held_out"

THEM, ME = "them", "me"
KINDS = ("question", "request", "risk", "misunderstanding", "contradiction")
MS_PER_CHAR = 66  # about 160 words per minute
DEFAULT_PAUSE_S = 0.6
THINKING_PAUSE_S = 4.0  # after a moment: he thinks, or reads the suggestion
SILENT_MS = 20_000
SAME_TURN_MS = 1500  # a speaker who goes on after a shorter pause has not finished the turn


class ScenarioError(ValueError):
    """A scenario file breaks a rule of the format; the message names the file."""


@dataclass(frozen=True)
class Moment:
    """Help is wanted after this line."""

    kind: str
    parts: tuple[str, ...]  # what the suggestion has to address
    never: tuple[str, ...] = ()  # what it must not say
    optional: bool = False  # help is neither expected nor wrong


@dataclass(frozen=True)
class Line:
    who: str
    text: str
    heard: str  # what speech recognition makes of it
    start_ms: int
    end_ms: int
    moment: Moment | None


@dataclass(frozen=True)
class Scenario:
    name: str
    title: str
    tags: tuple[str, ...]
    notes: str
    loudspeakers: bool  # the microphone hears the other side too
    lines: tuple[Line, ...]
    held_out: bool

    @property
    def end_ms(self) -> int:
        return self.lines[-1].end_ms

    def moments(self) -> list[tuple[int, Line]]:
        return [(i, line) for i, line in enumerate(self.lines) if line.moment]

    def silent_stretches(self) -> list[int]:
        """Durations of 20 s and more in which no help is wanted."""
        marks = [(0, 0)] + [(line.start_ms, self.window_end(i)) for i, line in self.moments()]
        marks.append((self.end_ms, self.end_ms))
        gaps = [b[0] - a[1] for a, b in zip(marks, marks[1:], strict=False)]
        return [gap for gap in gaps if gap >= SILENT_MS]

    def window_end(self, index: int) -> int:
        """Help for the line at `index` is of use until somebody speaks again."""
        following = self.lines[index + 1 : index + 2]
        return following[0].start_ms if following else self.lines[index].end_ms + 8000


def set_summary(scenarios: Sequence[Scenario]) -> dict[str, Any]:
    """What a set of scenarios contains."""
    stretches = [ms for s in scenarios for ms in s.silent_stretches()]
    moments = [line.moment for s in scenarios for line in s.lines if line.moment]
    return {
        "scenarios": len(scenarios),
        "minutes": round(sum(s.end_ms for s in scenarios) / 60_000, 1),
        "moments": sum(not moment.optional for moment in moments),
        "optional_moments": sum(moment.optional for moment in moments),
        "silent_stretches": len(stretches),
        "silent_minutes": round(sum(stretches) / 60_000, 1),
    }


def _keys(where: str, table: dict[str, Any], allowed: set[str]) -> None:
    if unknown := set(table) - allowed:
        raise ScenarioError(f"{where}: unknown key {', '.join(sorted(unknown))}")


def _moment(where: str, table: dict[str, Any]) -> Moment:
    _keys(where, table, {"kind", "parts", "never", "optional"})
    if table.get("kind") not in KINDS:
        raise ScenarioError(f"{where}: kind must be one of {', '.join(KINDS)}")
    if not table.get("parts"):
        raise ScenarioError(f"{where}: a moment needs the parts that an answer must cover")
    return Moment(
        table["kind"],
        tuple(table["parts"]),
        tuple(table.get("never", ())),
        table.get("optional", False),
    )


def parse(name: str, text: str, held_out: bool = False) -> Scenario:
    data = tomllib.loads(text)
    _keys(name, data, {"fictional", "title", "tags", "notes", "loudspeakers", "lines"})
    if data.get("fictional") is not True:
        raise ScenarioError(f"{name}: say `fictional = true`; only invented meetings belong here")
    lines: list[Line] = []
    position = 1000
    for number, raw in enumerate(data["lines"], 1):
        where = f"{name}: line {number}"
        _keys(where, raw, {THEM, ME, "pause", "heard", "moment"})
        if (THEM in raw) == (ME in raw):
            raise ScenarioError(f"{where}: give either them or me")
        who = THEM if THEM in raw else ME
        moment = _moment(where, raw["moment"]) if "moment" in raw else None
        if moment and who == ME:
            raise ScenarioError(f"{where}: a moment follows a line of the other side")
        last = lines[-1] if lines else None
        if last and last.moment and last.who == who and position - last.end_ms < SAME_TURN_MS:
            raise ScenarioError(f"{name}: line {number - 1}: the moment is in the middle of a turn")
        end = position + len(raw[who]) * MS_PER_CHAR
        lines.append(Line(who, raw[who], raw.get("heard", raw[who]), position, end, moment))
        pause = raw.get("pause", THINKING_PAUSE_S if moment else DEFAULT_PAUSE_S)
        position = end + round(pause * 1000)
    if not lines:
        raise ScenarioError(f"{name}: no lines")
    return Scenario(
        name,
        data["title"],
        tuple(data.get("tags", ())),
        data.get("notes", "").strip(),
        data.get("loudspeakers", False),
        tuple(lines),
        held_out,
    )


def load(folder: str, root: Path = ROOT) -> list[Scenario]:
    return [
        parse(path.stem, path.read_text(encoding="utf-8"), folder == HELD_OUT)
        for path in sorted((root / folder).glob("*.toml"))
    ]
