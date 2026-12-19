"""Soak test: a long synthetic stream through a session at real time.

Speech clips are joined with random pauses and a music-only stretch every ten clips, and
played through the client to the configured endpoints for `--minutes`. The report compares
final latency in the first and last ten minutes, memory growth of the client and the engine
over the last two hours (scaled down for shorter runs), and whether the journal exports.

Usage:
    uv run python scripts/soak.py --minutes 180 [--tones] [--engine-pid PID] [--out FILE]

Speech comes from the public evaluation samples (`li eval fetch`); `--tones` uses tones
instead, for the fake profile. The session goes to a temporary data directory. Exits with
status 1 when a check fails.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np

from live_interpreter.client.audio.source import FRAME_SAMPLES, Frame
from live_interpreter.client.session import Session, SessionError
from live_interpreter.client.status import Status
from live_interpreter.client.transcript.model import TranscriptError
from live_interpreter.config import load_config
from live_interpreter.protocol import SAMPLE_RATE, EngineInfo, Final, Message

LATENCY_WINDOW_MIN = 10
MEMORY_WINDOW_MIN = 120
MAX_MEMORY_GROWTH = 0.05
MUSIC_EVERY = 10  # clips
MUSIC_S = 10.0

type Samples = list[tuple[float, int | None, int | None]]  # minutes, client kB, engine kB


def tones() -> list[np.ndarray]:
    """Clips the fake engine hears as eight-word sentences."""
    t = np.arange(int(3.2 * SAMPLE_RATE)) / SAMPLE_RATE
    return [
        (amplitude * np.sin(2 * np.pi * 440 * t)).astype(np.float32) for amplitude in (0.52, 0.5)
    ]


def speech(cache: Path) -> list[np.ndarray]:
    import soundfile as sf

    from live_interpreter.eval.datasets import load_samples

    return [sf.read(s.audio, dtype="float32")[0] for s in load_samples(cache)]


class SoakSource:
    """Clips with random pauses and music, played at real time until `seconds` pass."""

    name = "file"

    def __init__(self, clips: list[np.ndarray], seconds: float, seed: int = 11) -> None:
        from live_interpreter.eval.replay import music

        self.clips = clips
        self.music = music(MUSIC_S)  # made once, so the source itself does not churn memory
        self.samples = int(seconds * SAMPLE_RATE)
        self.rng = random.Random(seed)
        self._stopped = False

    def stop(self) -> None:
        self._stopped = True

    def _pieces(self) -> Iterator[np.ndarray]:
        count = 0
        while True:
            yield self.clips[count % len(self.clips)]
            yield np.zeros(int(self.rng.uniform(0.5, 3.0) * SAMPLE_RATE), dtype=np.float32)
            count += 1
            if count % MUSIC_EVERY == 0:
                yield self.music

    async def frames(self) -> AsyncIterator[Frame]:
        started = time.monotonic()
        position = 0
        for piece in self._pieces():
            for i in range(0, len(piece), FRAME_SAMPLES):
                if self._stopped or position >= self.samples:
                    return
                chunk = piece[i : i + FRAME_SAMPLES]
                pcm = (np.clip(chunk, -1, 1) * 32767).astype("<i2").tobytes()
                position_ms = position * 1000 // SAMPLE_RATE
                position += len(chunk)
                await asyncio.sleep(max(0.0, started + position / SAMPLE_RATE - time.monotonic()))
                yield Frame(self.name, position_ms, pcm)


class Probe:
    """Session sink: final latency with its time, and memory samples of both processes."""

    def __init__(self, engine_pid: int | None) -> None:
        self.started = time.monotonic()
        self.origin: float | None = None  # the clock at session position 0
        self.finals: list[tuple[float, float]] = []  # minutes into the run, latency ms
        self.memory: Samples = []
        self.engine_pid = engine_pid
        self.profile: str | None = None
        self.states: list[str] = []

    def minutes(self) -> float:
        return (time.monotonic() - self.started) / 60

    def audio(self, source: str, end_ms: int) -> None:
        origin = time.monotonic() - end_ms / 1000
        self.origin = origin if self.origin is None else min(origin, self.origin)

    def on_engine(self, from_ms: int, endpoint: str, info: EngineInfo) -> None:
        self.profile = info.profile

    def on_event(self, source: str, msg: Message) -> None:
        if isinstance(msg, Final) and self.origin is not None:
            latency = time.monotonic() - (self.origin + msg.end_ms / 1000)
            self.finals.append((self.minutes(), 1000 * latency))

    def on_status(self, text: str) -> None:
        pass

    def on_state(self, status: Status) -> None:
        self.states.append(status.describe())

    def sample(self) -> None:
        self.memory.append((self.minutes(), rss_kb(None), rss_kb(self.engine_pid)))


def rss_kb(pid: int | None) -> int | None:
    """Resident memory of a process (this one for None), from ps on macOS and Linux."""
    import os

    target = os.getpid() if pid is None else pid
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(target)], capture_output=True, text=True)
    return int(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip() else None


def latency(finals: list[tuple[float, float]], start: float, end: float) -> dict[str, Any] | None:
    values = [ms for at, ms in finals if start <= at <= end]
    if not values:
        return None
    p50, p95 = np.percentile(values, [50, 95])
    return {"p50": round(p50), "p95": round(p95), "count": len(values)}


def growth(
    memory: list[tuple[float, int | None, int | None]], index: int, start: float
) -> float | None:
    """Relative growth between the first and the last samples after `start`, three each."""
    values = [sample[index] for sample in memory if sample[0] >= start]
    values = [v for v in values if v is not None]
    if len(values) < 6:
        return None
    first, last = statistics.mean(values[:3]), statistics.mean(values[-3:])
    return round((last - first) / first, 4)


def report(probe: Probe, minutes: float, journal: str | None) -> dict[str, Any]:
    from live_interpreter.eval.report import LIMITS

    window = min(LATENCY_WINDOW_MIN, minutes / 3)
    memory_from = minutes - min(MEMORY_WINDOW_MIN, 2 * minutes / 3)
    first = latency(probe.finals, 0, window)
    last = latency(probe.finals, minutes - window, minutes)
    checks: dict[str, bool | None] = {"journal exports": journal is None}
    limits = LIMITS.get(probe.profile or "")
    for name, measured in (("first", first), ("last", last)):
        checks[f"final latency, {name} window"] = (
            None
            if limits is None
            else measured is not None
            and measured["p50"] <= limits.final_p50
            and measured["p95"] <= limits.final_p95
        )
    client, engine = growth(probe.memory, 1, memory_from), growth(probe.memory, 2, memory_from)
    checks["client memory growth"] = None if client is None else client < MAX_MEMORY_GROWTH
    checks["engine memory growth"] = None if engine is None else engine < MAX_MEMORY_GROWTH
    return {
        "minutes": minutes,
        "profile": probe.profile,
        "latency_window_min": round(window, 2),
        "final_ms_first": first,
        "final_ms_last": last,
        "memory_from_min": round(memory_from, 2),
        "client_memory_growth": client,
        "engine_memory_growth": engine,
        "memory_kb": probe.memory,
        "states": probe.states,
        "journal_error": journal,
        "checks": checks,
    }


async def soak(session: Session, probe: Probe, interval_s: float) -> None:
    task = asyncio.create_task(session.run())
    while not task.done():
        if session.controller.pool and probe.engine_pid is None:
            managed = next(iter(session.controller.pool.managed.values()), None)
            if managed and managed.proc:
                probe.engine_pid = managed.proc.pid
        probe.sample()
        await asyncio.wait({task}, timeout=interval_s)
    await task


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Soak test: a long stream through a session.")
    parser.add_argument("--minutes", type=float, required=True, help="length of the stream")
    parser.add_argument("--config", type=Path, help="client configuration (default: the user's)")
    parser.add_argument("--tones", action="store_true", help="tones instead of speech")
    parser.add_argument("--cache", type=Path, default=Path("eval/cache/fleurs"))
    parser.add_argument("--engine-pid", type=int, help="engine process, when not managed")
    parser.add_argument("--out", type=Path, help="also save the report as JSON")
    args = parser.parse_args(argv[1:])
    clips = tones() if args.tones else speech(args.cache)
    probe = Probe(args.engine_pid)
    interval_s = min(30.0, max(1.0, args.minutes * 60 / 100))
    with TemporaryDirectory(prefix="li-soak-") as data_dir:
        config = replace(load_config(args.config), data_dir=Path(data_dir))
        source = SoakSource(clips, args.minutes * 60)
        session = Session(config, args.config, [source], [probe], "soak")
        controller_audio = session.controller.on_audio

        def audio(name: str, end_ms: int) -> None:
            controller_audio(name, end_ms)
            probe.audio(name, end_ms)

        session.controller.on_audio = audio
        try:
            asyncio.run(soak(session, probe, interval_s))
        except SessionError as exc:
            print(f"soak: the session failed: {exc}", file=sys.stderr)
            return 1
        try:
            session.finish()
            journal = None
        except (OSError, ValueError, TranscriptError) as exc:
            journal = str(exc)
    result = report(probe, args.minutes, journal)
    text = json.dumps(result, indent=2)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    for name, ok in result["checks"].items():
        print(f"{'skip' if ok is None else 'pass' if ok else 'FAIL'}  {name}")
    print(
        f"final latency first {result['final_ms_first']}, last {result['final_ms_last']}; "
        f"memory growth client {result['client_memory_growth']}, "
        f"engine {result['engine_memory_growth']}"
    )
    return 1 if any(ok is False for ok in result["checks"].values()) else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
