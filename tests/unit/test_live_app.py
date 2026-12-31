"""The brain of the live app: what the page is told when words, silence and echoes come in. The
models are scripted; nothing here listens or uses the network."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from live_interpreter.client.copilot import recap
from live_interpreter.client.copilot.models import Gateway, ModelError, ModelRequest
from live_interpreter.client.copilot.models.base import OnText, TextModel
from live_interpreter.client.live import brain
from live_interpreter.client.live.ahead import Ahead
from live_interpreter.client.live.lost import Watch
from live_interpreter.client.transcript import history
from live_interpreter.config import Config, load_config

CLIENT = "Have you built a booking system before?"
LOUD, QUIET = -20, -45


class Model(TextModel):
    """Translates anything, and has one suggestion."""

    recipient = None

    async def warm_up(self, system: str) -> None:
        pass

    async def ask(self, request: ModelRequest, on_text: OnText | None = None) -> str:
        await asyncio.sleep(0)
        text = "Có." if request.system == brain.SYSTEM else "question\nEN: Yes, I have.\nVI: Có."
        if request.system == recap.SYSTEM:
            text = "THEM [1] Send the logo tomorrow."
        if on_text:
            on_text(text)
        return text

    async def aclose(self) -> None:
        pass


class Page:
    """What the page was told, as the page would keep it."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def __call__(self, message: dict[str, Any]) -> None:
        self.sent.append(message)

    def events(self, kind: str) -> list[dict[str, Any]]:
        return [e for m in self.sent for e in m.get("show", []) if e["k"] == kind]

    def lines(self) -> dict[int, dict[str, Any]]:
        found: dict[int, dict[str, Any]] = {}
        for message in self.sent:
            for event in message.get("show", []):
                if event["k"] == "line":
                    found.setdefault(event["id"], {}).update(event)
                elif event["k"] == "drop":
                    found.pop(event["id"], None)
        return found

    @property
    def alert(self) -> str:
        alerts = self.events("alert")
        return alerts[-1]["text"] if alerts else ""


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    file = tmp_path / "config.toml"
    file.write_text(f'[client]\ndata_dir = "{tmp_path / "data"}"\n')
    monkeypatch.setattr(brain, "open_gateway", lambda *_: Gateway(Model(), 1000))
    monkeypatch.setattr(recap, "open_gateway", lambda *_: Gateway(Model(), 1000))
    return load_config(file)


@pytest.fixture
def now(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """The clock of the brain; the one of the event loop goes on."""
    clock = [0.0]
    monkeypatch.setattr(brain, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    return clock


def play(config: Config, script: Callable[[brain.Call], Awaitable[None]]) -> Page:
    page = Page()

    async def main() -> None:
        call = brain.Call(config, "", page)
        await script(call)
        await asyncio.sleep(0.05)
        await call.end()

    asyncio.run(main())
    return page


def test_the_client_is_shown_with_the_meaning(config: Config) -> None:
    async def script(call: brain.Call) -> None:
        call.hear("them", 0, CLIENT, True, 0, 2000, LOUD)

    [line] = play(config, script).lines().values()
    assert (line["who"], line["en"], line["vi"]) == ("them", CLIENT, "Có.")


def test_the_page_is_told_when_the_words_of_each_side_began(config: Config) -> None:
    """His own words come whole, after he stopped: the page puts them where they began."""

    async def script(call: brain.Call) -> None:
        call.hear("them", 0, CLIENT, True, 3000, 5000, LOUD)
        call.hear("me", 1, "Yes, last year for a dance school.", True, 1000, 2500, LOUD)

    lines = play(config, script).lines().values()
    assert sorted((line["at"], line["who"]) for line in lines) == [(1000, "me"), (3000, "them")]


def test_a_meaning_that_can_still_change_is_marked(config: Config) -> None:
    async def script(call: brain.Call) -> None:
        call.hear("them", 0, f"{CLIENT} And how long", False, 0, 3000, LOUD)
        await asyncio.sleep(0.05)
        call.hear("them", 0, f"{CLIENT} And how long did it take?", True, 0, 4000, LOUD)

    done = [e["done"] for e in play(config, script).events("line") if e.get("vi")]
    assert done[0] is False and done[-1] is True and done.count(True) == 1


def test_a_meaning_is_settled_when_the_end_brings_only_a_mark(config: Config) -> None:
    """The recognition closes "Good" as "Good.": nothing new to translate, and still the end."""

    async def script(call: brain.Call) -> None:
        call.hear("them", 0, "Good", False, 0, 500, LOUD)
        await asyncio.sleep(0.05)
        call.hear("them", 0, "Good.", True, 0, 600, LOUD)

    page = play(config, script)
    meanings = [(e["vi"], e["done"]) for e in page.events("line") if e.get("vi")]
    assert meanings == [("Có.", False), ("Có.", True)]


def test_only_the_button_agrees_to_send_text(config: Config) -> None:
    async def main() -> None:
        app = brain.Brain(config, Page())
        assert not app.agreed()
        await app.handle({"do": "start", "notes": ""})
        await app.handle({"do": "stop"})
        assert not app.agreed()
        await app.handle({"do": "agree"})
        assert app.agreed()

    asyncio.run(main())


def test_the_client_in_the_microphone_is_not_shown_twice(config: Config) -> None:
    async def script(call: brain.Call) -> None:
        call.hear("them", 0, CLIENT, True, 0, 2000, LOUD)
        call.hear("me", 0, CLIENT, True, 100, 2100, QUIET)
        call.hear("me", 1, "Yes, last year for a dance school.", True, 4000, 6000, LOUD)

    lines = play(config, script).lines().values()
    assert [(line["who"], line["en"]) for line in lines] == [
        ("them", CLIENT),
        ("me", "Yes, last year for a dance school."),
    ]


def test_a_client_who_is_heard_only_by_the_microphone_is_told_and_still_helped(
    config: Config, now: list[float]
) -> None:
    words = "So we run a bike shop and we need a booking system."

    async def script(call: brain.Call) -> None:
        call.silent(True)
        now[0] = 4.0
        call.hear("me", 0, "So we run a bike shop", False, 4000, 5000, LOUD)
        now[0] = 8.0
        call.hear("me", 0, words, True, 4000, 8000, LOUD)

    page = play(config, script)
    assert {"reconnect": True} in page.sent
    assert page.alert == brain.LOST
    [line] = page.lines().values()
    assert (line["who"], line["mic"], line["vi"]) == ("them", True, "Có.")


def test_a_client_heard_by_the_microphone_is_saved_once_and_as_the_client(
    config: Config, now: list[float]
) -> None:
    async def script(call: brain.Call) -> None:
        call.silent(True)
        now[0] = 4.0
        call.hear("me", 0, "So we run a bike shop.", True, 4000, 5000, LOUD)
        now[0] = 8.0
        call.hear("me", 1, "Can you send the estimate by Friday?", True, 6000, 8000, LOUD)

    play(config, script)
    [directory] = history.sessions_dir(config.data_dir).iterdir()
    said = [(s.source, s.text) for s in history.load_transcript(directory).segments]
    assert said == [
        ("mic-them", "So we run a bike shop."),
        ("mic-them", "Can you send the estimate by Friday?"),
    ]


def stopped(config: Config, page: Page, then: Callable[[brain.Brain], Awaitable[None]]) -> None:
    """A call in which the client promises something, up to the moment after Stop."""

    async def main() -> None:
        app = brain.Brain(config, page)
        await app.handle({"do": "start", "notes": ""})
        said = {"text": "I'll send you the logo tomorrow.", "final": True}
        await app.handle({"hear": "them", "seg": 0, **said, "start": 0, "end": 2000, "db": LOUD})
        await app.handle({"do": "stop"})
        await then(app)
        await app.close()

    asyncio.run(main())


async def recap_done(app: brain.Brain) -> None:
    await asyncio.sleep(0.05)


def test_the_recap_follows_the_call(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    ran: list[tuple[list[str], bytes | None]] = []

    def run(command: list[str], input: bytes | None = None, **_: object) -> None:
        ran.append((command, input))

    async def then(app: brain.Brain) -> None:
        await recap_done(app)
        monkeypatch.setattr(brain.subprocess, "run", run)
        await app.handle({"do": "copy-message"})
        await app.handle({"do": "open-recap"})

    page = Page()
    stopped(config, page, then)
    assert [e["state"] for e in page.events("recap")] == ["writing", "ready", "ready"]
    [(copy, message), (opened, _)] = ran
    assert copy == ["pbcopy"] and message and b"- Send the logo tomorrow." in message
    assert Path(opened[-1]).read_text().count("Send the logo tomorrow.") == 2


def test_without_a_recap_the_transcript_stays_and_it_can_be_written_again(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    works = recap.open_gateway

    def broken(*_: object) -> Gateway:
        raise ModelError("offline")

    async def then(app: brain.Brain) -> None:
        await recap_done(app)
        monkeypatch.setattr(recap, "open_gateway", works)
        await app.handle({"do": "write-recap"})
        await recap_done(app)

    page = Page()
    monkeypatch.setattr(recap, "open_gateway", broken)
    stopped(config, page, then)
    assert [e["state"] for e in page.events("recap")] == ["writing", "failed", "writing", "ready"]
    [directory] = history.sessions_dir(config.data_dir).iterdir()
    assert (directory / "transcript.md").is_file()
    assert f"li recap {directory.name}" in page.events("recap")[1]["text"]


def test_a_recap_does_not_keep_the_app_open(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def never(*_: object) -> None:
        await asyncio.sleep(60)

    async def then(app: brain.Brain) -> None:
        pass

    monkeypatch.setattr(recap, "create", never)
    page = Page()
    stopped(config, page, then)  # returns at once
    assert [e["state"] for e in page.events("recap")] == ["writing"]


def test_the_warning_goes_when_the_sound_is_back(config: Config, now: list[float]) -> None:
    async def script(call: brain.Call) -> None:
        call.silent(True)
        for at in (4.0, 8.0):
            now[0] = at
            call.hear("me", int(at), "So we run a bike shop near the river.", True, 0, 1, LOUD)
        call.silent(False)

    page = play(config, script)
    assert brain.LOST in [e["text"] for e in page.events("alert")]
    assert page.alert == ""


def test_late_words_are_said_and_taken_back(config: Config) -> None:
    async def script(call: brain.Call) -> None:
        call.slow(True)
        call.slow(False)

    assert [e["text"] for e in play(config, script).events("alert")] == [brain.SLOW, ""]


def test_his_own_long_answer_is_not_taken_for_the_client() -> None:
    """With headphones the microphone never hears the client."""
    watch = Watch()
    watch.heard_them()
    watch.silent(True, 0.0)
    assert [watch.spoken(i, 6, LOUD, 2.0 + i) for i in range(10)] == [""] * 10


def test_words_of_the_second_recognition_come_sooner_and_are_shown_once(config: Config) -> None:
    async def script(call: brain.Call) -> None:
        call.hear("them", 0, "Have you built a", False, 0, 1000, LOUD)
        call.hear_ahead("Have you built a booking system", False, 1500)
        assert [e["en"] for e in page_lines(call)] == ["Have you built a booking system"]
        call.hear("them", 0, CLIENT, True, 0, 2000, LOUD)
        call.hear_ahead(CLIENT, True, 2000)
        call.hear_ahead("before? And how long", False, 3000)
        call.hear("them", 1, "And how long does it take?", True, 2500, 4000, LOUD)

    def page_lines(call: brain.Call) -> list[dict[str, Any]]:
        assert isinstance(call.send, Page)
        return list(call.send.lines().values())

    lines = play(config, script).lines().values()
    assert [line["en"] for line in lines] == [CLIENT, "And how long does it take?"]


@pytest.mark.parametrize(
    ("first", "second", "joined"),
    [
        ("Nice and how long would the", "how long would the first version", None),
        ("Nice and how long would the 1", "how long would the 1st version", None),
        ("Nice and how long would the", "how long would the", ""),
        ("Nice and how long would the", "a sentence that is not there at all", ""),
        ("Nice", "Nice and how long", ""),  # one word can agree by chance
        ("we have the", "we have the " + "bike " * 9, ""),
    ],
)
def test_only_words_after_the_same_words_are_added(
    first: str, second: str, joined: str | None
) -> None:
    both = Ahead()
    both.first(first, False)
    both.second(second, False)
    whole = "Nice and how long would the " + second.split("the ")[-1] if joined is None else joined
    assert both.text() == whole
