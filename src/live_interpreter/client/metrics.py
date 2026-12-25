"""Session metrics: latency and reliability numbers for `metrics.json`, never any text.

A sink of the session: it times engine events as they arrive. The controller adds when
each piece of audio was handed to the link, and the caption view when a caption showed.
"""

from __future__ import annotations

import json
import statistics
import time
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from live_interpreter.protocol import EngineInfo, Final, Gap, Message, Partial, Translation

from .status import Status

METRICS_JSON = "metrics.json"


def percentiles(values: list[float]) -> dict[str, int] | None:
    if not values:
        return None
    p95 = (
        values[0]
        if len(values) == 1
        else statistics.quantiles(values, n=20, method="inclusive")[18]
    )
    return {"p50": round(statistics.median(values)), "p95": round(p95), "count": len(values)}


class SessionMetrics:
    """Calls come from the session thread, except `shown`, which may come from the window's;
    each call only appends to its own lists."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._origin: dict[str, float] = {}  # per source: the clock at session position 0
        self._seen: set[int] = set()
        self._finals: dict[int, tuple[float, float]] = {}  # seg: (arrival, speech end)
        self.latency: dict[str, list[float]] = {
            "first_partial": [],
            "final": [],
            "translation": [],
            "caption_shown": [],
        }
        self.translations = Counter[str]()
        self.gaps = Counter[str]()  # milliseconds by reason
        self.gap_count = 0
        self.engines: list[dict[str, str]] = []
        self.failovers = 0  # changes of the endpoint in use
        self.reconnects = 0
        self._endpoint: str | None = None
        self.copilot: dict[str, Any] | None = None  # its own numbers, when it ran

    # Inputs ----------------------------------------------------------------------------------

    def audio(self, source: str, end_ms: int) -> None:
        """Audio up to `end_ms` was handed to the link just now. The earliest such moment
        fixes when the session position was spoken, as capture adds little delay."""
        origin = self.clock() - end_ms / 1000
        self._origin[source] = min(origin, self._origin.get(source, origin))

    def _spoken(self, source: str, ms: int) -> float | None:
        origin = self._origin.get(source)
        return None if origin is None else origin + ms / 1000

    def on_engine(self, from_ms: int, endpoint: str, info: EngineInfo) -> None:
        engine = {"endpoint": endpoint, "profile": info.profile, "asr": info.asr, "mt": info.mt}
        if engine not in self.engines:
            self.engines.append(engine)

    def on_event(self, source: str, msg: Message) -> None:
        now = self.clock()
        if isinstance(msg, Partial | Final) and msg.seg not in self._seen:
            self._seen.add(msg.seg)
            if (start := self._spoken(source, msg.start_ms)) is not None:
                self.latency["first_partial"].append(now - start)
        if isinstance(msg, Final):
            end = self._spoken(source, msg.end_ms)
            if end is not None:
                self.latency["final"].append(now - end)
                self._finals[msg.seg] = (now, end)
        elif isinstance(msg, Translation):
            self.translations["failed" if msg.error else "done"] += 1
            if msg.text is not None and (final := self._finals.get(msg.seg)):
                self.latency["translation"].append(now - final[0])
        elif isinstance(msg, Gap):
            self.gap_count += 1
            self.gaps[msg.reason] += msg.end_ms - msg.start_ms

    def shown(self, seg: int) -> None:
        """The caption of `seg` became visible."""
        if final := self._finals.get(seg):
            self.latency["caption_shown"].append(self.clock() - final[1])

    def on_status(self, text: str) -> None:
        pass

    def on_state(self, status: Status) -> None:
        if status.state == "reconnecting":
            self.reconnects += 1
        elif status.state == "live":
            if self._endpoint is not None and status.endpoint != self._endpoint:
                self.failovers += 1
            self._endpoint = status.endpoint

    # Output ----------------------------------------------------------------------------------

    def report(self) -> dict[str, Any]:
        return {
            "latency_ms": {
                name: percentiles([1000 * value for value in values])
                for name, values in self.latency.items()
            },
            "translations": {
                "done": self.translations["done"],
                "failed": self.translations["failed"],
            },
            "failovers": self.failovers,
            "reconnects": self.reconnects,
            "gaps": {"count": self.gap_count, "ms_by_reason": dict(self.gaps)},
            "dropped_audio_ms": self.gaps["replay_overflow"],
            "engines": self.engines,
            **({"copilot": self.copilot} if self.copilot is not None else {}),
        }

    def write(self, directory: Path) -> Path:
        path = directory / METRICS_JSON
        path.write_text(json.dumps(self.report(), indent=2) + "\n", encoding="utf-8")
        return path
