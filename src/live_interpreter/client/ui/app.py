"""Running sessions behind a window: each on its own thread with its own event loop, sinks
that hand events to the user interface thread, and the controller the menu bar item drives.
No Qt here."""

from __future__ import annotations

import asyncio
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from live_interpreter.config import Config
from live_interpreter.protocol import EngineInfo, Message

from ..audio import AudioError, AudioSource
from ..audio.tap import helper_path, running_apps
from ..copilot import consent, notes, recap
from ..copilot.coach import View
from ..copilot.models import AgreementNeeded, ModelError, open_gateway
from ..copilot.runner import Copilot, open_copilot
from ..session import (
    Session,
    SessionError,
    SessionSink,
    live_sources,
    recover_sessions,
)
from ..status import Status
from ..transcript import history
from ..transcript.model import TranscriptError
from .captions_model import CaptionsModel

type Post = Callable[[Callable[[], None]], None]
"""Runs a function on the user interface thread; callable from any thread."""


class PostingSink:
    """Passes every call on to a sink that lives on the user interface thread."""

    def __init__(self, target: SessionSink, post: Post) -> None:
        self.target = target
        self.post = post

    def on_engine(self, from_ms: int, endpoint: str, info: EngineInfo) -> None:
        self.post(lambda: self.target.on_engine(from_ms, endpoint, info))

    def on_event(self, source: str, msg: Message) -> None:
        self.post(lambda: self.target.on_event(source, msg))

    def on_status(self, text: str) -> None:
        self.post(lambda: self.target.on_status(text))

    def on_state(self, status: Status) -> None:
        self.post(lambda: self.target.on_state(status))


class SessionThread:
    """Runs a session on its own thread, so the window never waits for engines or disks.

    `on_done(markdown, error)` is called on that thread once the transcript is finalised.
    """

    def __init__(
        self, session: Session, on_done: Callable[[Path | None, str | None], None]
    ) -> None:
        self.session = session
        self.on_done = on_done
        self.thread = threading.Thread(target=self._main, name="session", daemon=True)
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop = False

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        """Ask for an orderly stop; callable from any thread."""
        self._stop = True
        if loop := self._loop:
            loop.call_soon_threadsafe(self.session.stop)

    def join(self, timeout: float | None = None) -> None:
        self.thread.join(timeout)

    async def _run(self) -> None:
        self._loop = asyncio.get_running_loop()
        if self._stop:  # asked before the loop existed
            self.session.stop()
        await self.session.run()

    def _main(self) -> None:
        error = None
        try:
            asyncio.run(self._run())
        except SessionError as exc:
            error = str(exc)
        try:
            markdown = self.session.finish()
        except OSError as exc:  # the window must still learn that the session ended
            markdown, error = None, f"the transcript could not be saved: {exc}"
        self.on_done(markdown, error)


@dataclass(frozen=True)
class RecentSession:
    title: str
    started_at: datetime
    directory: Path


class AppController:
    """What the menu bar item does, without Qt: one session at a time with the chosen
    playback source and microphone, recent sessions, and quitting in order.

    Calls come from the user interface thread, and so do the callbacks: `on_change` after
    any change, `on_saved(markdown, error)` when a session ends, `on_quit` when it is time
    to leave and `on_show_original(on)` for the caption window.
    """

    def __init__(
        self,
        config: Config,
        config_path: Path | None,
        model: CaptionsModel,
        post: Post,
        sources: Callable[[Config, Callable[[str], None]], list[AudioSource]] = live_sources,
        opener: Callable[[Path], None] = history.open_markdown,
    ) -> None:
        self.config = config
        self.config_path = config_path
        self.model = model
        self.post = post
        self.sources = sources
        self.opener = opener
        self.source = config.source
        self.mic = config.mic
        self.copilot_on = config.copilot.enabled
        self.notes = config.copilot.notes
        self.copilot: Copilot | None = None  # of the running session
        self.view: View | None = None  # where suggestions go; without it there are none
        self.confirm: Callable[[str], bool] = lambda text: False
        self.on_copilot: Callable[[Copilot | None], None] = lambda copilot: None
        self.show_original = model.show_original
        self.last_transcript: Path | None = None
        self.error: str | None = None
        self.thread: SessionThread | None = None
        self.quitting = False
        self.on_change: Callable[[], None] = lambda: None
        self.on_saved: Callable[[Path | None, str | None], None] = lambda markdown, error: None
        self.recapping: Path | None = None  # the session whose recap is being written
        self.on_recap: Callable[[Path | None, str | None], None] = lambda markdown, error: None
        self.on_quit: Callable[[], None] = lambda: None
        self.on_show_original: Callable[[bool], None] = model.set_show_original

    @property
    def running(self) -> bool:
        return self.thread is not None

    def status(self) -> str:
        if self.running:
            return self.model.status.describe()
        return f"stopped: {self.error}" if self.error else "not running"

    def start(self) -> None:
        if self.running:
            return
        chosen = replace(self.config.copilot, enabled=self.copilot_on, notes=self.notes)
        config = replace(self.config, source=self.source, mic=self.mic, copilot=chosen)
        notice = self.model.on_status
        self.model.clear()
        copilot = open_copilot(config, self.view, notice) if self.view else None
        if copilot:
            config = replace(config, mic=True)

        def status(text: str) -> None:  # capture warnings come from the session thread
            self.post(lambda: notice(text))

        try:
            sources = self.sources(config, status)
        except AudioError as exc:
            self.error = str(exc)
            self.on_change()
            return
        recover_sessions(config, notice)
        self.error = None
        sinks = [PostingSink(self.model, self.post)]
        session = Session(
            config,
            self.config_path,
            sources,
            sinks,
            copilot=copilot,
            on_microphone=lambda state: self.post(lambda: self.model.set_microphone(state)),
        )
        self.model.on_shown = session.metrics.shown
        self.thread = SessionThread(session, lambda md, err: self.post(lambda: self._done(md, err)))
        self.thread.start()
        self.copilot = copilot
        self.on_copilot(copilot)
        self.on_change()

    def stop(self) -> None:
        if self.thread:
            self.thread.stop()

    def _done(self, markdown: Path | None, error: str | None) -> None:
        chosen = self.copilot.notes if self.copilot else None
        self.thread = None  # it returns right after handing over the result
        self.copilot = None
        self.on_copilot(None)
        self.error = error
        if markdown:
            self.last_transcript = markdown
        self.on_saved(markdown, error)
        self.on_change()
        if self.quitting:
            self.on_quit()
        elif markdown and chosen:
            self._recap(markdown.parent, chosen)

    def write_recap(self) -> None:
        """The recap of the last session, when it has none."""
        if self.last_transcript:
            try:
                chosen = notes.load(self.config.data_dir, self.notes)
            except notes.NotesError:
                chosen = notes.Notes()
            self._recap(self.last_transcript.parent, chosen)

    def _recap(self, directory: Path, chosen: notes.Notes) -> None:
        """Written in the background: another call may begin meanwhile."""
        self.recapping = directory
        self.on_change()

        def work() -> None:
            markdown = error = None
            try:
                markdown = recap.create(self.config, directory, chosen)
            except (ModelError, TranscriptError, OSError) as exc:
                error = recap.later(directory.name, exc)
            self.post(lambda: done(markdown, error))

        def done(markdown: Path | None, error: str | None) -> None:
            if self.recapping == directory:
                self.recapping = None
            self.on_recap(markdown, error)
            self.on_change()

        threading.Thread(target=work, name="recap", daemon=True).start()

    def last_recap(self) -> Path | None:
        """The recap of the last session, if there is one."""
        found = self.last_transcript and self.last_transcript.parent / recap.RECAP_MD
        return found if found and found.is_file() else None

    def set_source(self, source: str) -> None:
        """`system`, or `app:<bundle identifier>`; used by the next session."""
        self.source = source
        self.on_change()

    def set_mic(self, on: bool) -> None:
        """Used by the next session."""
        self.mic = on
        self.on_change()

    def set_copilot(self, on: bool) -> None:
        """Used by the next session. A recipient outside this Mac needs the user's agreement."""
        if on:
            try:
                open_gateway(self.config)
            except AgreementNeeded as needed:
                if not self.confirm(consent.notice(needed.recipient)):
                    return self.on_change()
                consent.agree(self.config.data_dir, needed.recipient)
            except ModelError as exc:
                self.error = str(exc)
                return self.on_change()
        self.error = None
        self.copilot_on = on
        self.on_change()

    def note_folders(self) -> list[str]:
        return notes.names(self.config.data_dir)

    def set_notes(self, name: str) -> None:
        """The notes folder for the next session; empty for none."""
        self.notes = name
        self.on_change()

    def open_notes(self) -> None:
        """The folder that holds the notes folders, in the Finder."""
        folder = self.config.data_dir / notes.CONTEXTS
        folder.mkdir(parents=True, exist_ok=True)
        subprocess.run(["open", str(folder)], check=False)

    def set_show_original(self, on: bool) -> None:
        self.show_original = on
        self.on_show_original(on)
        self.on_change()

    def running_apps(self) -> list[tuple[str, str]]:
        """Running applications as (bundle identifier, name), by name; none without the
        capture helper."""
        try:
            apps = running_apps(helper_path())
        except AudioError:
            return []
        return sorted(apps, key=lambda app: app[1].casefold())

    def recent(self, limit: int = 8) -> list[RecentSession]:
        root = history.sessions_dir(self.config.data_dir)
        return [
            RecentSession(s.info.title, s.info.started_at, root / s.info.id)
            for s in history.list_sessions(root)[:limit]
            if not history.is_live(root / s.info.id)
        ]

    def open_transcript(self, directory: Path) -> None:
        self._open(self.opener, directory)

    def open_recap(self, markdown: Path) -> None:
        self._open(history.open_file, markdown)

    def _open(self, opener: Callable[[Path], None], path: Path) -> None:
        try:
            opener(path)
        except (OSError, TranscriptError) as exc:
            self.error = str(exc)
            self.on_change()

    def quit(self) -> None:
        """Stop the session in order, keep its transcript, then leave."""
        if self.running:
            self.quitting = True
            self.stop()
        else:
            self.on_quit()
