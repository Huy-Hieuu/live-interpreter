"""Connects the parts: hears both sides, prepares early, and decides what is on the screen.

It runs in the event loop of the session. Whatever goes wrong here ends in a notice; nothing
reaches the session, so captions and transcript never depend on it.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import Counter
from collections.abc import Callable
from typing import Any, Protocol

from live_interpreter.protocol import Final, Message, Partial

from . import check, prompt
from .gate import asks, same, worth_asking
from .models import Gateway, ModelError, ModelRequest
from .notes import Notes
from .turns import Turns, quiet_needed, words

SETTLE_S = 0.05  # a final in the middle of speech is followed at once by the next partial
EARLY_GAP_S = 1.5  # between two requests made while the other side is speaking
LATE_S = 5.0  # after the end of the turn an answer is of no use any more
TIMEOUT_S = 4.5
STAYS_S = 30.0
ANSWERED_S = 1.5  # without a word of the user after his answer
MOVED_ON_WORDS = 8  # of the other side, after which a suggestion belongs to the past
MIC = "mic"


class View(Protocol):
    """The screen. Calls come from the event loop of the session."""

    def show(self, say: str, vi: str, why: str) -> None:
        """A new suggestion; it replaces the one before."""
        ...

    def gist(self, vi: str, why: str) -> None:
        """The Vietnamese of the suggestion that is on the screen."""
        ...

    def hide(self) -> None: ...

    def notice(self, text: str) -> None:
        """The state of the copilot; empty when it works."""
        ...


class _Job:
    """One request and what has come back so far."""

    def __init__(self, text: str, early: bool) -> None:
        self.text = text
        self.early = early
        self.released = False  # the turn has ended with this text
        self.shown = False
        self.done = False  # the answer is complete, or there will be none
        self.received = ""
        self.answer = prompt.Answer()
        self.say: str | None = None  # after the check
        self.safe_vi: str | None = None  # the meaning of a safe line that replaced the answer
        self.gist: tuple[str, str] = ("", "")  # the Vietnamese and the reason on the screen
        self.task: asyncio.Task[None] | None = None


class Coach:
    def __init__(
        self,
        gateway: Gateway,
        notes: Notes,
        view: View,
        log: Callable[[dict[str, Any]], None] = lambda entry: None,
    ) -> None:
        self.gateway = gateway
        self.notes = notes
        self.view = view
        self.log = log  # what was shown, for the session directory
        self.system = prompt.system(notes)
        self.turns = Turns()
        self.counts = Counter[str]()
        self._loop = asyncio.get_running_loop()
        self._job: _Job | None = None
        self._shown: _Job | None = None
        self._last_say: str | None = None
        self._ended = False  # the current text of the other side has been dealt with
        self._speaking = False  # the user
        self._words_since = 0  # of the other side since the suggestion appeared
        self._deadline = 0.0
        self._early_at = float("-inf")
        self._origin = float("inf")  # loop time of session position 0
        self._timers: dict[str, asyncio.TimerHandle] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._limited = False

    # Session events --------------------------------------------------------------------------

    def on_event(self, source: str, msg: Message) -> None:
        if not isinstance(msg, Partial | Final) or not msg.text.strip():
            return
        self._origin = min(self._origin, self._loop.time() - msg.end_ms / 1000)
        if source == MIC:
            self._user_said(msg)
        else:
            self._they_said(msg)

    def _they_said(self, msg: Partial | Final) -> None:
        before = words(self.turns.text())
        if self._ended:
            # More words after the turn was dealt with begin a new one. While the answer is
            # still being prepared, they belong to the same turn.
            job = self._job
            waiting = job is not None and not job.shown and not job.done
            if not waiting:
                if job is not self._shown:
                    self._job = None  # the same question later needs its own answer
                self.turns.next_turn()
                before = []
            self._ended = False
        self.turns.heard(msg)
        text = self.turns.text()
        grown = len(words(text)) - len(before)
        if self._job and not self._job.shown and grown > 0:
            self._job.released = False  # the turn goes on
        if self._shown:
            self._words_since += max(0, grown)
            if self._words_since >= MOVED_ON_WORDS:
                self._hide("moved_on")
        if self.turns.open:
            self._cancel_timer("turn")
        else:
            quiet = self._loop.time() - self._origin - msg.end_ms / 1000
            wait = max(SETTLE_S, quiet_needed(text) - quiet)
            self._timer("turn", wait, self._turn_ended)
        self._prepare(text)

    def _user_said(self, msg: Partial | Final) -> None:
        if not self.turns.spoken(msg):
            if self._speaking and isinstance(msg, Final):
                self._timer("answered", ANSWERED_S, self._user_finished)
            return
        self._speaking = True
        self._cancel_timer("turn")
        self._drop_job()
        self.turns.next_turn()
        self.turns.open = ""
        self._ended = True
        # Partials stop when he stops, and the final may be missing after a failure
        self._timer("answered", ANSWERED_S if isinstance(msg, Final) else 5.0, self._user_finished)

    def _user_finished(self) -> None:
        self._speaking = False
        self._hide("answered")

    # Requests --------------------------------------------------------------------------------

    def _prepare(self, text: str) -> None:
        """Ask while they are still speaking, when what they said so far is complete."""
        now = self._loop.time()
        if (
            self._speaking
            or quiet_needed(text) > 0.7
            or not asks(text)
            or not worth_asking(text)
            or now - self._early_at < EARLY_GAP_S
            or (self._job and same(self._job.text, text))
        ):
            return
        self._early_at = now
        self._start(text, early=True)

    def _turn_ended(self) -> None:
        text = self.turns.text()
        self._ended = True
        behind = self._loop.time() - self._origin - self.turns.lines[-1].end_ms / 1000
        self._deadline = self._loop.time() + LATE_S - behind
        if self._speaking or behind > LATE_S or not worth_asking(text):
            self._drop_job()
            return
        if not (self._job and same(self._job.text, text)):
            self._start(text, early=False)
        if self._job:
            self._job.released = True
            self.counts["turns"] += 1
            self.counts["prepared"] += self._job.early
            self._show()

    def _start(self, text: str, early: bool) -> None:
        self._drop_job()
        if self.gateway.limited():
            if not self._limited:
                self.view.notice("Hourly limit reached. I only answer when you ask me.")
            self._limited = True
            return
        self._limited = False
        job = self._job = _Job(text, early)
        body = prompt.request(self.turns.recent(), text, self._last_say)
        job.task = asyncio.create_task(self._ask(job, body))
        self._tasks.add(job.task)
        job.task.add_done_callback(self._tasks.discard)

    def _drop_job(self) -> None:
        job, self._job = self._job, None
        # An answer on the screen still gets its Vietnamese
        if job and job.task and not job.shown:
            job.task.cancel()

    async def _ask(self, job: _Job, body: str) -> None:
        request = ModelRequest(self.system, body, timeout_s=TIMEOUT_S)

        def received(text: str) -> None:
            job.received += text
            self._read(job, complete=False)

        for attempt in (1, 2):
            job.received, job.answer = "", prompt.Answer()
            try:
                job.received = await self.gateway.ask(request, received)
            except ModelError as exc:
                self.view.notice(f"Copilot not available: {exc}")
                if attempt == 2 or not job.released or self._loop.time() > self._deadline - 1:
                    if self._job is job:
                        self._job = None  # the end of the turn asks again
                    return
                continue
            self.view.notice("")
            job.done = True
            self._read(job, complete=True)
            return

    def _read(self, job: _Job, complete: bool) -> None:
        if not complete and "\n" not in job.received[len("silent") :]:
            return
        answer = job.answer = prompt.read(job.received, complete)
        if answer.kind is None or answer.kind == prompt.SILENT:
            return
        if answer.say and job.say is None:
            say = check.trimmed(answer.say)
            reason = check.problem(say, self.notes, self.turns.said())
            if reason is None:
                job.say = say
            else:
                self.counts[f"rejected: {reason}"] += 1
                if safe := check.SAFE.get(answer.kind):
                    job.say, job.safe_vi = safe
            self._show()
        if job.shown and self._shown is job and job.gist != (gist := self._gist(job)):
            job.gist = gist
            self.view.gist(*gist)

    # The screen ------------------------------------------------------------------------------

    def _show(self) -> None:
        job = self._job
        if job is None or job.shown or not job.released or job.say is None:
            return
        if self._speaking or self._loop.time() > self._deadline:
            self.counts["too_late"] += 1
            self._drop_job()
            return
        self._hide("replaced")
        job.shown = True
        self._shown = job
        self._last_say = job.say
        self._words_since = 0
        self.counts["shown"] += 1
        job.gist = self._gist(job)
        self.view.show(job.say, *job.gist)
        self.log(
            {
                "at_ms": round((self._loop.time() - self._origin) * 1000),
                "kind": job.answer.kind,
                "say": job.say,
            }
        )
        self._timer("stays", STAYS_S, lambda: self._hide("old"))

    def _gist(self, job: _Job) -> tuple[str, str]:
        """The meaning in Vietnamese, and a reason where he may not have seen the problem."""
        if job.safe_vi is not None:  # the model's own belongs to the words that were rejected
            return job.safe_vi, ""
        vi = job.answer.vi or ""
        why = "" if job.answer.kind == "question" else job.answer.why or ""
        known = (self.notes.public, self.turns.said())
        if check.unknown_figures(vi, *known):
            vi = ""
        return vi, "" if check.unknown_figures(why, *known) else why

    def _hide(self, reason: str) -> None:
        if self._shown is None:
            return
        self._shown = None
        self._cancel_timer("stays")
        self.counts[f"left: {reason}"] += 1
        self.view.hide()

    def dismiss(self) -> None:
        self._hide("dismissed")
        self._drop_job()

    # Timers and end --------------------------------------------------------------------------

    def _timer(self, name: str, seconds: float, action: Callable[[], None]) -> None:
        self._cancel_timer(name)
        self._timers[name] = self._loop.call_later(seconds, action)

    def _cancel_timer(self, name: str) -> None:
        if timer := self._timers.pop(name, None):
            timer.cancel()

    def report(self) -> dict[str, Any]:
        """For `metrics.json`: numbers only."""
        return {**self.gateway.report(), "echoes": self.turns.echoes, "counts": dict(self.counts)}

    async def aclose(self) -> None:
        for name in list(self._timers):
            self._cancel_timer(name)
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._hide("end")
        await self.gateway.aclose()
