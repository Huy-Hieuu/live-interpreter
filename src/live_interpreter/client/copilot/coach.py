"""Connects the parts: hears both sides, prepares early, and decides what is on the screen.

It runs in the event loop of the session. Whatever goes wrong here ends in a notice; nothing
reaches the session, so captions and transcript never depend on it.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from typing import Any, Protocol

from live_interpreter.protocol import Activity, Final, Message, Partial, Translation

from . import check, prompt
from .figures import unknown_in_meaning
from .gate import People, asks, same, worth_asking
from .memory import Memory
from .models import Gateway, ModelError, ModelRequest
from .notes import Notes
from .terms import Terms
from .turns import QUIET_S, THEM, Turns, quiet_needed, words

SETTLE_S = 0.05  # a final in the middle of speech is followed at once by the next partial
BREATH_S = 0.7  # a shorter pause may be a breath between two sentences
NOISE_S = 2.0  # voice without new words, for example music: it does not keep a turn open
EARLY_GAP_S = 1.5  # between two requests made while the other side is speaking
LATE_S = 5.0  # after the end of the turn an answer is of no use any more
TIMEOUT_S = 4.5
TAKES_PART_S = 60.0  # after his own words, a question in a group can still be for him
STAYS_S = 30.0
ANSWERED_S = 1.5  # without a word of the user after his answer
WORDS_S = 1.5  # until the engine sends the first words of a sound in the microphone
MOVED_ON_WORDS = 8  # of the other side, after which a suggestion belongs to the past
MIC = "mic"
WISH_TIMEOUT_S = 10.0  # he asked for it and waits
ASKED, TYPED = "asked", "typed"
ASKED_LINES = 40  # how far back a question is still "just now"
KEPT_TRANSLATIONS = 200
# Only he himself replaces what he asked for within this time; reading a question is quicker
HELD_S, ASKED_HELD_S = 10.0, 4.0


class View(Protocol):
    """The screen. Calls come from the event loop of the session."""

    def show(self, kind: str, say: str, vi: str, why: str) -> None:
        """A new suggestion; it replaces the one before. `kind` is one of `prompt.KINDS`, ASKED
        for words of the other side, or TYPED for his own words in English."""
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

    def __init__(self, text: str, early: bool = False, wish: str | None = None) -> None:
        self.text = text
        self.early = early
        self.wish = wish  # what the user asked for; None for a suggestion of our own
        self.typed = ""  # what he wants to say, in Vietnamese
        self.seg = 0  # of the words of the other side that are shown
        self.released = False  # the turn has ended with this text
        self.shown = False
        self.done = False  # the answer is complete, or there will be none
        self.received = ""
        self.answer = prompt.Answer()
        self.say: str | None = None  # after the check
        self.unchecked = ""  # the answer before claims without a source were cut
        self.call = ""  # what had been said at that moment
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
        on_request: Gateway | None = None,
    ) -> None:
        self.gateway = gateway
        # Its instructions differ, and a command would have to start again for each change
        self.on_request = on_request or gateway
        self.notes = notes
        self.view = view
        self.log = log  # what was shown, for the session directory
        self.system = prompt.system(notes)
        self.request_system = prompt.system(notes, prompt.ON_REQUEST)
        self.people = People.of(notes.public)
        self.terms = Terms.of(notes.public)
        self.turns = Turns()
        self.memory = Memory()
        self.counts = Counter[str]()
        self._loop = asyncio.get_running_loop()
        self._job: _Job | None = None
        self._shown: _Job | None = None
        self._last_say: str | None = None
        self._ended = False  # the current text of the other side has been dealt with
        # Whether the other side is speaking; None when the engine does not say it
        self._hears: bool | None = None
        self._quiet_from = 0  # ms in the session, where the other side stopped
        self._speaking = False  # the user
        self._sounds = False  # the microphone hears speech, perhaps not yet recognised
        self._spoke_at = float("-inf")
        self._answering = False  # he has spoken since the suggestion appeared
        self._held_until = 0.0  # what he asked for stays on the screen
        self._words_since = 0  # of the other side since the suggestion appeared
        self._deadline = 0.0
        self._early_at = float("-inf")
        self._origin = float("inf")  # loop time of session position 0
        self._timers: dict[str, asyncio.TimerHandle] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._limited = False
        self._ways = 0  # how often he asked for another way to say it
        self._translations: dict[int, str] = {}

    # Session events --------------------------------------------------------------------------

    def on_event(self, source: str, msg: Message) -> None:
        if isinstance(msg, Translation) and msg.text and source != MIC:
            self._translated(msg.seg, msg.text)
        if isinstance(msg, Activity):
            self._origin = min(self._origin, self._loop.time() - msg.at_ms / 1000)
            if source == MIC:
                self._microphone(msg.speaking)
            else:
                self._activity(msg)
        if not isinstance(msg, Partial | Final) or not msg.text.strip():
            return
        self._origin = min(self._origin, self._loop.time() - msg.end_ms / 1000)
        # Only here: the captions and the transcript keep what was recognised
        msg = replace(msg, text=self.terms.correct(msg.text))
        if source == MIC:
            self._user_said(msg)
        else:
            self._they_said(msg)

    def _waiting(self) -> bool:
        """The answer to this turn is still being prepared."""
        return self._job is not None and not self._job.shown and not self._job.done

    def _activity(self, msg: Activity) -> None:
        """The engine heard that the other side stopped or goes on, before it closes the
        segment. The words up to a pause have come before it."""
        self._hears = msg.speaking
        if self._ended and not self._waiting():
            return
        text = self.turns.text()
        if not text:
            return
        if not msg.speaking:
            self._quiet_from = msg.at_ms
            self._prepare(text, at_pause=True)
        elif self._job and not self._job.shown and not self._job.wish:
            self._job.released = False  # the turn may go on
        self._wait_for_the_end(text)

    def _wait_for_the_end(self, text: str) -> None:
        quiet = self._loop.time() - self._origin - self._quiet_from / 1000
        needed = quiet_needed(text)
        if self._hears:
            quiet, needed = 0.0, max(needed, NOISE_S)
        elif self._hears is False:  # without these events, only the long pause sends a final
            needed = max(needed, BREATH_S)
        self._timer("turn", max(SETTLE_S, needed - quiet), self._turn_ended)

    def _they_said(self, msg: Partial | Final) -> None:
        before = words(self.turns.text())
        ended = self._ended
        if ended and not self._waiting():
            # More words after the turn was dealt with begin a new one. While the answer is
            # still being prepared, they belong to the same turn.
            if self._job is not self._shown:
                self._job = None  # the same question later needs its own answer
            self.turns.next_turn()
            before = []
        self.turns.heard(msg)
        text = self.turns.text()
        grown = len(words(text)) - len(before)
        if ended and grown <= 0:
            return  # the same words again, now as a final
        self._ended = False
        self._quiet_from = msg.end_ms
        if self._job and not self._job.shown and not self._job.wish and grown > 0:
            self._job.released = False  # the turn goes on
        if self._shown:
            self._words_since += max(0, grown)
            if self._words_since >= MOVED_ON_WORDS and self._loop.time() >= self._held_until:
                self._hide("moved_on")
        if self.turns.open:
            self._cancel_timer("turn")
        else:
            self._wait_for_the_end(text)
        self._prepare(text)

    def _user_said(self, msg: Partial | Final) -> None:
        if not self.turns.spoken(msg):
            if self._speaking and isinstance(msg, Final):
                self._timer("answered", ANSWERED_S, self._user_finished)
            return
        self._speaking = True
        self._spoke_at = self._loop.time()
        self._answering = True
        self._cancel_timer("turn")
        self._drop_job()
        self.turns.next_turn()
        self._ended = True
        # Partials stop when he stops, and the final may be missing after a failure
        self._timer("answered", ANSWERED_S if isinstance(msg, Final) else 5.0, self._user_finished)

    def _microphone(self, speaking: bool) -> None:
        """Somebody speaks into the microphone; the words follow about a second later. A new
        suggestion waits until it is known whether he answers by himself."""
        self._sounds = speaking
        if speaking:
            self._timer("words", WORDS_S, lambda: self._microphone(False))
        else:
            self._cancel_timer("words")
            self._show()

    def _user_finished(self) -> None:
        self._speaking = False
        if self._answering:  # not when it appeared, on his request, in the middle of his words
            self._hide("answered")

    # Requests --------------------------------------------------------------------------------

    def _prepare(self, text: str, at_pause: bool = False) -> None:
        """Ask before the turn has ended, when what they said so far is complete. At a pause it
        probably ends here; while they speak, only a question or a risk is worth a request."""
        now = self._loop.time()
        if (
            self._speaking
            or quiet_needed(text) > QUIET_S["complete"]
            or not self._worth_asking(text)
            or not (at_pause or (asks(text) and now - self._early_at >= EARLY_GAP_S))
            or (self._job and same(self._job.text, text))
        ):
            return
        self._early_at = now
        self._start(text, early=True)

    def _turn_ended(self) -> None:
        text = self.turns.text()
        self._ended = True
        behind = self._loop.time() - self._origin - self._quiet_from / 1000
        self._deadline = self._loop.time() + LATE_S - behind
        if self._speaking or behind > LATE_S or not self._worth_asking(text):
            self._drop_job()
            return
        if not (self._job and same(self._job.text, text)):
            self._start(text, early=False)
        if self._job:
            self._job.released = True
            self.counts["turns"] += 1
            self.counts["prepared"] += self._job.early
            self._show()

    def _worth_asking(self, text: str) -> bool:
        takes_part = self._loop.time() - self._spoke_at < TAKES_PART_S
        return worth_asking(text) and self.people.may_mean_him(text, takes_part)

    def _start(self, text: str, early: bool) -> None:
        self._drop_job()
        if self._job:
            return  # he waits for something that he asked for
        if self.gateway.limited():
            if not self._limited:
                self.view.notice("copilot: hourly limit reached, only on request")
            self._limited = True
            return
        self._limited = False
        self._request(_Job(text, early))

    def _request(self, job: _Job) -> None:
        self._job = job
        new = check.unknown_figures(job.text, self.notes.public) if self.notes.public else ()
        lines = self.turns.recent()
        recall = self.memory.recall
        earlier = recall(self.turns.lines, lines[0].start_ms, job.text) if lines else []
        body = prompt.request(
            lines, job.text, self._last_say, job.wish, job.typed, sorted(new), earlier
        )
        job.task = asyncio.create_task(self._ask(job, body))
        self._tasks.add(job.task)
        job.task.add_done_callback(self._tasks.discard)

    def _drop_job(self, by_user: bool = False) -> None:
        job = self._job
        if job and job.wish and not job.shown and not job.done and not by_user:
            return
        self._job = None
        # An answer on the screen still gets its Vietnamese
        if job and job.task and not job.shown:
            job.task.cancel()

    async def _ask(self, job: _Job, body: str) -> None:
        timeout = WISH_TIMEOUT_S if job.wish else TIMEOUT_S
        system = self.request_system if job.wish else self.system
        gateway = self.on_request if job.wish else self.gateway
        request = ModelRequest(system, body, timeout_s=timeout)

        def received(text: str) -> None:
            job.received += text
            self._read(job, complete=False)

        for attempt in (1, 2):
            job.received, job.answer = "", prompt.Answer()
            try:
                job.received = await gateway.ask(request, received, by_user=bool(job.wish))
            except ModelError as exc:
                self.view.notice(f"copilot not available: {exc}")
                late = not job.wish and self._loop.time() > self._deadline - 1
                if attempt == 2 or not job.released or late:
                    if self._job is job:
                        self._job = None  # the end of the turn asks again
                    return
                continue
            self.view.notice("")
            answer = prompt.read(job.received, complete=True)
            if answer.kind in prompt.KINDS and not answer.say and attempt == 1:
                self.counts["incomplete"] += 1  # it decided that he needs words, and stopped
                continue
            job.done = True
            self._read(job, complete=True)
            if job.answer.kind is None:  # it declined or talked about the task: not a silence
                self.counts["no_answer"] += 1
            if job.wish and not job.shown:
                self.view.notice("copilot: the model gave no words this time")
            return

    def _read(self, job: _Job, complete: bool) -> None:
        if not complete and "\n" not in job.received[len("silent") :]:
            return
        answer = prompt.read(job.received, complete)
        if answer == job.answer:
            return  # no line has been completed since the last time
        job.answer = answer
        if answer.kind is None or answer.kind == prompt.SILENT:
            return
        if answer.say and job.say is None:
            say = answer.say
            if not job.typed:
                job.call = self.turns.said()
                job.unchecked = check.trimmed(say)
                say, _ = check.sourced(job.unchecked, None, self.notes.public, job.call)
                self.counts["shortened"] += say != job.unchecked
            reason = check.problem(
                say, self.notes, self.turns.said(), bool(job.typed), self.turns.said_by_him()
            )
            if reason is None:
                job.say = say
            else:
                self.counts[f"rejected: {reason}"] += 1
                if not job.typed and (safe := check.SAFE.get(answer.kind)):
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
        if self._sounds and not job.wish and not self._speaking:
            return
        if not job.wish and (self._speaking or self._loop.time() > self._deadline):
            self.counts["too_late"] += 1
            self._drop_job()
            return
        if not job.wish and self._shown and self._loop.time() < self._held_until:
            self._deadline = max(self._deadline, self._held_until + 1)
            self._timer("held", self._held_until - self._loop.time(), self._show)
            return
        kind = TYPED if job.typed else job.answer.kind or "question"
        self._last_say = job.say
        self.counts["shown"] += 1
        self._present(job, kind, job.say, self._gist(job))
        self.log(
            {
                "at_ms": round((self._loop.time() - self._origin) * 1000),
                "kind": kind,
                "say": job.say,
            }
        )

    def _present(self, job: _Job, kind: str, text: str, gist: tuple[str, str]) -> None:
        self._hide("replaced")
        job.shown = True
        job.gist = gist
        self._shown = job
        self._answering = False
        self._words_since = 0
        held = ASKED_HELD_S if kind == ASKED else HELD_S if job.wish else 0
        self._held_until = self._loop.time() + held
        self.view.show(kind, text, *gist)
        self._timer("stays", STAYS_S, lambda: self._hide("old"))

    def _gist(self, job: _Job) -> tuple[str, str]:
        """The meaning in Vietnamese, and a reason where he may not have seen the problem."""
        if job.safe_vi is not None:  # the model's own belongs to the words that were rejected
            return job.safe_vi, ""
        vi = job.answer.vi or ""
        if job.typed:
            return vi, ""
        vi = check.meaning_of(job.unchecked, job.answer.say or "", vi)
        vi = check.sourced(job.unchecked, vi, self.notes.public, job.call)[1] or ""
        why = "" if job.answer.kind == "question" else job.answer.why or ""
        known = (self.notes.public, self.turns.said())
        if unknown_in_meaning(vi, *known):
            vi = ""
        return vi, "" if unknown_in_meaning(why, *known) else why

    def _hide(self, reason: str) -> None:
        if self._shown is None:
            return
        self._shown = None
        self._cancel_timer("stays")
        self.counts[f"left: {reason}"] += 1
        self.view.hide()

    # What the user asks for ------------------------------------------------------------------

    def help(self) -> None:
        """Words for this moment. Again while they are visible: another way to respond."""
        wish = prompt.HELP
        if self._shown and self._shown.say and not self._shown.typed:
            wish = prompt.OTHER_WAYS[self._ways % len(prompt.OTHER_WAYS)]
            self._ways += 1
            text = self._shown.text
        else:
            self._ways = 0
            text = self.turns.latest()
        if not text:
            self.view.notice("copilot: nobody has said anything yet")
            return
        self._wish(_Job(text, wish=wish))

    def say_in_english(self, typed: str) -> None:
        job = _Job(self.turns.latest(), wish=prompt.TRANSLATE)
        job.typed = typed
        self._wish(job)

    def _wish(self, job: _Job) -> None:
        self._drop_job(by_user=True)
        job.released = True
        self.counts["asked_for"] += 1
        self.view.notice("copilot: preparing…")
        self._request(job)

    def what_was_asked(self) -> None:
        """The last question of the other side, from what is already known."""
        if asks(said := self.turns.unclosed()):
            job = _Job(said)
        else:
            theirs = [line for line in self.turns.lines if line.who == THEM][-ASKED_LINES:]
            line = next((line for line in theirs[::-1] if asks(line.text)), None)
            if line is None:
                self.view.notice("copilot: I have heard no question yet")
                return
            job = _Job(line.text)
            job.seg = line.seg
        self._present(job, ASKED, job.text, (self._translations.get(job.seg, ""), ""))

    def _translated(self, seg: int, text: str) -> None:
        self._translations[seg] = text
        while len(self._translations) > KEPT_TRANSLATIONS:
            del self._translations[next(iter(self._translations))]
        if self._shown and seg and self._shown.seg == seg:
            self.view.gist(text, "")

    def dismiss(self) -> None:
        self._hide("dismissed")
        self._drop_job(by_user=True)

    # Timers and end --------------------------------------------------------------------------

    def _timer(self, name: str, seconds: float, action: Callable[[], None]) -> None:
        self._cancel_timer(name)
        self._timers[name] = self._loop.call_later(seconds, action)

    def _cancel_timer(self, name: str) -> None:
        if timer := self._timers.pop(name, None):
            timer.cancel()

    def report(self) -> dict[str, Any]:
        """For `metrics.json`: numbers only."""
        return {
            **self.gateway.report(),
            "on_request": self.on_request.report(),
            "echoes": self.turns.echoes,
            "counts": dict(self.counts),
        }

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
        await self.on_request.aclose()
