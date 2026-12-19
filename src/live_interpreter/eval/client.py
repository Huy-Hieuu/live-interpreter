"""Replays the evaluation stream through the complete client: the file source, the session
with its engine pool and links, the caption model and the caption window (offscreen), and
records when each caption became visible."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from live_interpreter.client.audio.file import FileSource
from live_interpreter.client.session import Session
from live_interpreter.client.status import Status
from live_interpreter.config import Config
from live_interpreter.protocol import EngineInfo, Final, Message, Partial, Translation

from .metrics import Received, Sent
from .replay import Replay, ReplayError


@dataclass(frozen=True)
class ClientReplay(Replay):
    shown: dict[int, float]  # session segment: when its caption became visible


class _Recorder:
    """Session sink that keeps the engine events with their arrival times."""

    def __init__(self) -> None:
        self.engine: EngineInfo | None = None
        self.received: list[Received] = []

    def on_engine(self, from_ms: int, endpoint: str, info: EngineInfo) -> None:
        self.engine = self.engine or info

    def on_event(self, source: str, msg: Message) -> None:
        if isinstance(msg, Partial | Final) or (
            isinstance(msg, Translation) and self.engine and self.engine.mt
        ):
            self.received.append(Received(msg, time.monotonic()))

    def on_status(self, text: str) -> None:
        pass

    def on_state(self, status: Status) -> None:
        pass


def replay_through_client(config: Config, config_path: Path | None, wav: Path) -> ClientReplay:
    """Play `wav` at real time through a session on the configured endpoints. The session's
    transcript goes to a temporary data directory, so it never joins the user's sessions."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # before Qt starts
    from live_interpreter.client.ui.app import PostingSink
    from live_interpreter.client.ui.captions_model import CaptionsModel
    from live_interpreter.client.ui.captions_window import Poster, application, show_session

    application()
    poster = Poster()
    recorder = _Recorder()
    sent: list[Sent] = []
    shown: dict[int, float] = {}
    with TemporaryDirectory(prefix="li-eval-") as data_dir:
        config = replace(config, data_dir=Path(data_dir))
        model = CaptionsModel(config.caption_lines)
        sinks = [recorder, PostingSink(model, poster.post)]
        session = Session(config, config_path, [FileSource(wav)], sinks, "evaluation")

        def audio(source: str, end_ms: int) -> None:
            session.metrics.audio(source, end_ms)
            sent.append(Sent(end_ms, time.monotonic()))

        def on_shown(seg: int) -> None:
            session.metrics.shown(seg)
            shown.setdefault(seg, time.monotonic())

        session.controller.on_audio = audio
        model.on_shown = on_shown
        _, error = show_session(config, model, session, poster)
    if error:
        raise ReplayError(error)
    if recorder.engine is None:
        raise ReplayError("no engine answered")
    return ClientReplay(recorder.engine, recorder.received, sent, shown)
