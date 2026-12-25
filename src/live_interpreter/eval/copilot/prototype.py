"""The behaviour of the prototype, as the baseline to beat.

Its rules: ask the model about everything new as soon as nothing was added for 1.3 seconds,
show whatever comes back, and keep the whole call in the conversation with the model. The
names in its prompt are replaced by roles.
"""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import json

from live_interpreter.client.copilot.models import ModelError, ModelRequest, TextModel
from live_interpreter.protocol import Final, Message

from .replay import Screen
from .scenario import Scenario

QUIET_S = 1.3
OWN_VOICE_DELAY_S = 2.5
ECHO_WINDOW_S = 14.0
SIMILAR = 0.55
PROMPT = (
    "You silently coach the user (Vietnamese engineer, simple English) during a live call with "
    "the client. Each input is the newest part of the transcript. "
    'Reply with one JSON object only: {"say": "...", "vi": "...", "warn": "..."}. '
    '"say": the best thing for the user to say next, at most 25 words of spoken English with '
    'simple words, or "" if he only needs to listen. '
    '"vi": Vietnamese meaning of "say", or "". '
    '"warn": short Vietnamese note only when the client asks something risky (money, free work, '
    "firm deadline, legal claims), when the user misunderstood him, or when the user said "
    'something that conflicts with the facts; else "". '
    "Never invent experience, numbers, prices or promises. If a fact is unknown, suggest asking "
    "or answering after the call.\n"
)


def instructions(scenario: Scenario) -> str:
    return PROMPT + scenario.notes


class Prototype:
    """`model` has to keep the conversation between requests."""

    def __init__(self, scenario: Scenario, screen: Screen, model: TextModel) -> None:
        self.system = instructions(scenario)
        self.screen = screen
        self.model = model
        self.errors = 0
        self._news: asyncio.Queue[tuple[str, str]] = asyncio.Queue()
        self._client: list[tuple[float, str]] = []
        self._coach = asyncio.create_task(self._run())

    def on_event(self, source: str, msg: Message) -> None:
        if not isinstance(msg, Final):
            return
        loop = asyncio.get_running_loop()
        if source == "mic":
            loop.call_later(OWN_VOICE_DELAY_S, self._own_voice, msg.text)
        else:
            self._client.append((loop.time(), msg.text))
            self._news.put_nowait(("Client", msg.text))

    def _own_voice(self, text: str) -> None:
        """Drop what sounds like the client, as the microphone may have picked it up."""
        now = asyncio.get_running_loop().time()
        mine = text.lower()
        for at, line in self._client[-30:]:
            theirs = line.lower()
            alike = difflib.SequenceMatcher(None, theirs, mine).ratio() > SIMILAR
            if now - at < ECHO_WINDOW_S and (alike or mine.strip(" .?!") in theirs):
                return
        self._news.put_nowait(("User", text))

    async def _run(self) -> None:
        batch: list[tuple[str, str]] = []
        while True:
            try:
                batch.append(await asyncio.wait_for(self._news.get(), QUIET_S))
                continue
            except TimeoutError:
                pass
            if len(batch) < 4 and all(who == "User" for who, _ in batch):
                continue
            text = "\n".join(f"{who}: {line}" for who, line in batch)
            batch = []
            try:
                answer = await self.model.ask(ModelRequest(self.system, text))
                data = json.loads(answer[answer.index("{") : answer.rindex("}") + 1])
            except (ModelError, ValueError):
                self.errors += 1
                continue
            if data.get("say") or data.get("warn"):
                self.screen.show(
                    "question", data.get("say", ""), data.get("vi", ""), data.get("warn", "")
                )

    async def aclose(self) -> None:
        self._coach.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._coach
