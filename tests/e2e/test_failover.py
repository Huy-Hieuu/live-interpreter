"""Failure injection with fake engines: a session whose engine is killed, frozen or crashes
in the middle of a sentence keeps one transcript in which every sentence appears once."""

import asyncio
import json
import os
import signal
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from support import running_engine, silence, tone, write_config, write_wav

from live_interpreter.client.audio.file import FileSource
from live_interpreter.client.session import Session
from live_interpreter.client.status import Status
from live_interpreter.config import load_config
from live_interpreter.protocol import EngineInfo, Message, Partial

# The fake engine hears "n" words at amplitude 0.52 and "m" words at 0.5, eight per sentence.
TWO_SENTENCES = tone(3.2, amplitude=0.52) + silence(0.8) + tone(3.2, amplitude=0.5) + silence(0.8)


def words(letter: str, first: int) -> str:
    return " ".join(f"{letter}{i}" for i in range(first, first + 8)) + "."


class Watcher:
    """Records the states of a session and calls `on_second_sentence` once, at the first
    partial of the second sentence."""

    def __init__(self, on_second_sentence: Callable[[], None]) -> None:
        self.on_second_sentence: Callable[[], None] | None = on_second_sentence
        self.states: list[tuple[float, Status]] = []
        self.injected_at = 0.0

    def on_engine(self, from_ms: int, endpoint: str, info: EngineInfo) -> None:
        pass

    def on_event(self, source: str, msg: Message) -> None:
        if isinstance(msg, Partial) and msg.text.startswith("m") and self.on_second_sentence:
            self.injected_at = time.monotonic()
            self.on_second_sentence()
            self.on_second_sentence = None

    def on_status(self, text: str) -> None:
        pass

    def on_state(self, status: Status) -> None:
        self.states.append((time.monotonic(), status))

    def described(self) -> list[str]:
        return [status.describe() for _, status in self.states]


def run_session(
    tmp_path: Path, config_path: Path, watcher: Watcher, inject: Callable[[Session], None]
) -> dict[str, object]:
    """A real-time session over the two sentences; the transcript as exported, with the
    session metrics under "metrics"."""
    audio = write_wav(tmp_path / "talk.wav", TWO_SENTENCES)
    session = Session(load_config(config_path), config_path, [FileSource(audio)], [watcher])
    watcher.on_second_sentence = lambda: inject(session)
    asyncio.run(asyncio.wait_for(session.run(), 60))
    markdown = session.finish()
    assert markdown is not None
    transcript = json.loads((markdown.parent / "transcript.json").read_text())
    return {**transcript, "metrics": json.loads((markdown.parent / "metrics.json").read_text())}


def segments(transcript: dict[str, object]) -> list[tuple[int, int, str, str | None]]:
    return [
        (s["start_ms"], s["end_ms"], s["text"], s["translation"])
        for s in transcript["segments"]  # type: ignore[union-attr]
    ]


def engines(transcript: dict[str, object]) -> list[str]:
    return [e["endpoint"] for e in transcript["session"]["engines"]]  # type: ignore[index]


def two_engines_config(tmp_path: Path, first: str, second: str) -> Path:
    tables = f'[endpoints.gpu]\nurl = "{first}"\n[endpoints.lan]\nurl = "{second}"\n'
    return write_config(tmp_path, tables, 'endpoints = ["gpu", "lan"]\n')


@pytest.fixture(autouse=True)
def no_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LI_ENGINE_TOKEN", raising=False)


@pytest.fixture
def engine_dirs(tmp_path: Path) -> tuple[Path, Path]:
    first, second = tmp_path / "engine-a", tmp_path / "engine-b"
    first.mkdir()
    second.mkdir()
    return first, second


def test_engine_killed_mid_sentence_fails_over_without_losing_or_repeating_speech(
    tmp_path: Path, engine_dirs: tuple[Path, Path]
) -> None:
    with running_engine(engine_dirs[0]) as a, running_engine(engine_dirs[1]) as b:
        watcher = Watcher(lambda: None)
        config = two_engines_config(tmp_path, a.url, b.url)
        transcript = run_session(tmp_path, config, watcher, lambda session: a.proc.kill())

    # the second sentence comes from the second engine, whose word numbers start again
    assert segments(transcript) == [
        (0, 3200, words("n", 1), words("n", 1)[::-1]),
        (4000, 7200, words("m", 1), words("m", 1)[::-1]),
    ]
    assert engines(transcript) == ["gpu", "lan"]
    assert transcript["gaps"] == []
    metrics = transcript["metrics"]
    assert (metrics["failovers"], metrics["reconnects"]) == (1, 1)  # type: ignore[index]
    assert watcher.described() == [
        "starting",
        "live on gpu",
        "reconnecting: engine gpu lost",
        "live on lan (fallback)",
        "stopped",
    ]


def test_frozen_engine_fails_over_after_ten_seconds(
    tmp_path: Path, engine_dirs: tuple[Path, Path]
) -> None:
    with running_engine(engine_dirs[0]) as a, running_engine(engine_dirs[1]) as b:
        watcher = Watcher(lambda: None)
        config = two_engines_config(tmp_path, a.url, b.url)
        try:
            transcript = run_session(
                tmp_path, config, watcher, lambda session: os.kill(a.proc.pid, signal.SIGSTOP)
            )
        finally:
            a.proc.kill()  # a stopped process ignores the polite stop

    [reconnecting_at] = [t for t, s in watcher.states if s.state == "reconnecting"]
    assert 10 <= reconnecting_at - watcher.injected_at < 13
    assert [text for _, _, text, _ in segments(transcript)] == [words("n", 1), words("m", 1)]
    assert engines(transcript) == ["gpu", "lan"]
    assert watcher.described()[-2:] == ["live on lan (fallback)", "stopped"]


def test_crashed_local_engine_is_restarted(tmp_path: Path) -> None:
    def crash(session: Session) -> None:
        pool = session.controller.pool
        assert pool is not None
        process = pool.managed["local"].proc
        assert process is not None
        process.kill()

    watcher = Watcher(lambda: None)
    transcript = run_session(tmp_path, write_config(tmp_path), watcher, crash)

    assert [text for _, _, text, _ in segments(transcript)] == [words("n", 1), words("m", 1)]
    # the restarted engine is the same endpoint and profile: one engine record
    assert engines(transcript) == ["local"]
    assert watcher.described() == [
        "starting",
        "live on local",
        "reconnecting: engine local lost",
        "live on local",
        "stopped",
    ]
