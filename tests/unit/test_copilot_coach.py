"""When suggestions appear and leave, with a scripted model and exact times. The fake loop has
no real delay, so every time below is a time in the call."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from support import VirtualLoop, write_config

from live_interpreter.client import headless
from live_interpreter.client.audio import AudioError, AudioSource
from live_interpreter.client.copilot import prompt
from live_interpreter.client.copilot.coach import Coach
from live_interpreter.client.copilot.models import Gateway, ModelError, ModelRequest
from live_interpreter.client.copilot.models.base import OnText, TextModel
from live_interpreter.client.copilot.notes import Notes
from live_interpreter.config import Config, load_config
from live_interpreter.protocol import Activity, Final, Partial

ANSWER = "question\nEN: I can start in June.\nVI: Tháng Sáu tôi bắt đầu được."
SAY = "I can start in June."
NOTES = Notes("I can start in June. My rate is 45 dollars.", "My lowest rate is 40 dollars.")


class Model(TextModel):
    """Answers with `answers` in turn (the last one repeats): the first line after `first_s`
    seconds, a line each `line_s`. An exception is raised instead."""

    recipient = None

    def __init__(self, *answers: str | ModelError, first_s: float = 0.6) -> None:
        self.answers = list(answers)
        self.first_s = first_s
        self.asked: list[ModelRequest] = []
        self.cancelled = 0

    async def warm_up(self, system: str) -> None:
        pass

    async def ask(self, request: ModelRequest, on_text: OnText | None = None) -> str:
        self.asked.append(request)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        try:
            await asyncio.sleep(self.first_s)
            if isinstance(answer, ModelError):
                raise answer
            for line in answer.splitlines(keepends=True):
                if on_text:
                    on_text(line)
                await asyncio.sleep(0.2)
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        return answer

    async def aclose(self) -> None:
        pass


class Call:
    """A call in which recognition is 0.8 s behind; what the screen did, with times."""

    def __init__(self, model: Model, per_hour: int, notes: Notes, always: bool = False) -> None:
        self.model = model
        self.loop = asyncio.get_running_loop()
        self.screen: list[tuple[float, str, str]] = []
        gateway = Gateway(model, per_hour, self.loop.time)
        self.coach = Coach(gateway, notes, self, always=always)
        self.seg = 0

    def _note(self, what: str, text: str = "") -> None:
        self.screen.append((round(self.loop.time(), 2), what, text))

    def show(self, kind: str, say: str, vi: str, why: str) -> None:
        self._note("show", say)
        if vi:
            self._note("gist", vi)

    def gist(self, vi: str, why: str) -> None:
        self._note("gist", vi)

    def hide(self) -> None:
        self._note("hide")

    def beside(self, about: str, kind: str, say: str, vi: str, why: str) -> None:
        self._note("beside", f"{about} -> {say} / {vi}")

    def notice(self, text: str) -> None:
        self._note("notice", text)

    async def until(self, at: float) -> None:
        await asyncio.sleep(at - self.loop.time())

    async def says(self, source: str, start: float, end: float, text: str) -> None:
        """A final that arrives 0.8 s after the end of the words."""
        await self.until(end + 0.8)
        self.seg += 1
        times = {"start_ms": round(start * 1000), "end_ms": round(end * 1000)}
        self.coach.on_event(
            source, Final(seg=self.seg, text=text, committed_ms=times["end_ms"], **times)
        )

    async def partial(self, source: str, start: float, end: float, text: str) -> None:
        await self.until(end + 0.3)
        times = {"start_ms": round(start * 1000), "end_ms": round(end * 1000)}
        self.coach.on_event(source, Partial(seg=self.seg + 1, text=text, stable=0, **times))

    async def activity(self, speaking: bool, at: float, source: str = "system") -> None:
        await self.until(at + (0.15 if speaking else 0.43))
        self.coach.on_event(source, Activity(speaking=speaking, at_ms=round(at * 1000)))

    async def pauses(self, start: float, end: float, text: str) -> None:
        """All words so far as a partial, and then the news that the speaker stopped."""
        times = {"start_ms": round(start * 1000), "end_ms": round(end * 1000)}
        await self.until(end + 0.42)
        self.coach.on_event("system", Partial(seg=self.seg + 1, text=text, stable=0, **times))
        await self.activity(False, end)

    async def closes(self, start: float, end: float, text: str) -> None:
        """The final after a long pause, from an engine that reports the short one."""
        await self.until(end + 0.6)
        self.seg += 1
        times = {"start_ms": round(start * 1000), "end_ms": round(end * 1000)}
        self.coach.on_event(
            "system", Final(seg=self.seg, text=text, committed_ms=times["end_ms"], **times)
        )

    def of(self, what: str) -> list[tuple[float, str]]:
        return [(at, text) for at, name, text in self.screen if name == what]


def run(
    model: Model,
    script: Callable[[Call], Awaitable[None]],
    per_hour: int = 400,
    notes: Notes = NOTES,
    always: bool = False,
) -> tuple[Call, dict[str, Any]]:
    async def main() -> tuple[Call, dict[str, Any]]:
        call = Call(model, per_hour, notes, always)
        await script(call)
        report = call.coach.report()
        await call.coach.aclose()
        return call, report

    with asyncio.Runner(loop_factory=VirtualLoop) as runner:
        return runner.run(main())


FOLLOW = "follow\nEN: Which shop is the busiest?\nVI: Tiệm nào đông nhất?"
STORY = "We have three shops near the river."


def test_with_always_a_story_gets_words_too() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2.0, STORY)
        await call.until(45)

    call, _ = run(Model(FOLLOW), script, always=True)
    assert [say for _, say in call.of("show")] == ["Which shop is the busiest?"]
    assert not call.of("hide")[:-1]  # it stays until something newer comes, or the end


@pytest.mark.parametrize("interrupted_by", ["system", "mic"])
def test_an_answer_that_comes_too_late_goes_to_the_list(interrupted_by: str) -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2.0, QUESTION)
        await call.until(4.0)  # the turn is over and the model is still thinking
        await call.says(interrupted_by, 3.4, 4.4, "But let me first say something else here.")
        await call.until(12)

    late, _ = run(Model(ANSWER, FOLLOW, first_s=2.5), script, always=True)
    [(_, beside)] = late.of("beside")
    assert beside == f"{QUESTION} -> {SAY} / Tháng Sáu tôi bắt đầu được."
    assert SAY not in [say for _, say in late.of("show")]

    without, _ = run(Model(ANSWER, FOLLOW, first_s=2.5), script)
    assert not without.of("beside")


def test_with_always_the_words_of_a_question_are_enough() -> None:
    """The recogniser of the app sends the mark about a second after the last word."""

    async def script(call: Call) -> None:
        await call.activity(True, 1)
        await call.pauses(1, 3, "So when can you start")
        await call.until(4.4)
        times = {"start_ms": 1000, "end_ms": 3000}
        call.coach.on_event(
            "system", Partial(seg=1, text="So when can you start?", stable=0, **times)
        )
        await call.until(12)

    call, _ = run(Model(ANSWER), script, always=True)
    [(at, _)] = call.of("show")
    assert at <= 4.3 and len(call.model.asked) == 1  # not asked again for the mark

    hanging, _ = run(
        Model(ANSWER), lambda call: _pauses_after(call, "So when can you start the"), always=True
    )
    assert not hanging.model.asked  # the sentence goes on


async def _pauses_after(call: Call, text: str) -> None:
    await call.activity(True, 1)
    await call.pauses(1, 3, text)
    await call.until(3.9)


def _asked_in_two_parts(first: str, rest: str, *answers: str) -> Call:
    """`rest` is recognised only when the voice has stopped, as in the app."""

    async def script(call: Call) -> None:
        await call.activity(True, 1)
        await call.until(3)
        times = {"start_ms": 1000, "end_ms": 3000, "stable": 0}
        call.coach.on_event("system", Partial(seg=1, text=first, **times))
        await call.activity(False, 4)
        await call.until(4.9)
        call.coach.on_event("system", Partial(seg=1, text=f"{first} {rest}", **times))
        await call.until(14)

    call, _ = run(Model(*answers), script, always=True)
    return call


BUILT = "question\nEN: Yes, I built one for a school.\nVI: Có."
SOON = "Have you built a booking system"


def test_an_answer_that_was_ready_early_is_shown_when_he_stops_and_then_checked() -> None:
    other = "question\nEN: Yes, last year I built one for a school.\nVI: Có, năm ngoái."
    call = _asked_in_two_parts(SOON, "like this before?", BUILT, other)
    [(at, say)] = call.of("show")
    assert say == "Yes, I built one for a school." and at < 4.9  # before the last words came
    assert len(call.model.asked) == 2 and "like this before?" in call.model.asked[1].prompt
    early, checked = (prompt.AT_ONCE in request.prompt for request in call.model.asked)
    assert early and not checked  # only the first one has to hurry


def test_an_early_answer_gives_way_when_the_whole_question_needs_another_one() -> None:
    call = _asked_in_two_parts(
        SOON, "in your team?", BUILT, "question\nEN: No, we have not.\nVI: Chưa."
    )
    assert [say for _, say in call.of("show")] == [
        "Yes, I built one for a school.",
        "No, we have not.",
    ]


@pytest.mark.parametrize(
    ("second", "shown"),
    [
        ("question\nEN: Yes, I can start in June.\nVI: Tháng Sáu.", 1),
        ("question\nEN: You pay in two parts.\nVI: Trả hai lần.", 2),
    ],
)
def test_a_ready_answer_does_not_wait_until_they_stop_talking(second: str, shown: int) -> None:
    first = "question\nEN: I can start in June.\nVI: Tháng Sáu tôi bắt đầu được."

    async def script(call: Call) -> None:
        await call.activity(True, 0)
        await call.until(2)
        times = {"start_ms": 0, "end_ms": 2000, "stable": 0}
        call.coach.on_event("system", Partial(seg=1, text="When can you start", **times))
        await call.until(3)
        assert not call.of("show")  # the question may go on
        call.coach.on_event("system", Partial(seg=1, text="When can you start?", **times))
        await call.until(3.7)
        more = "When can you start? And who pays for the servers in the first year?"
        call.coach.on_event("system", Partial(seg=1, text=more, **times))
        await call.activity(False, 5.1)
        await call.until(12)

    call, _ = run(Model(first, second), script, always=True)
    says = call.of("show")
    assert says[0][1] == "I can start in June." and says[0][0] < 3.2
    assert len(says) == shown


def test_an_answer_does_not_wait_for_the_reason_of_a_question() -> None:
    async def script(call: Call) -> None:
        def heard(text: str) -> None:
            msg = Partial(seg=1, text=text, start_ms=1000, end_ms=3000, stable=0)
            call.coach.on_event("system", msg)

        await call.activity(True, 1)
        await call.until(3)
        heard("Does it work on a phone")
        await call.until(3.2)
        heard("Does it work on a phone? Because my team is")
        await call.until(5)
        heard("Does it work on a phone? Because my team is outside most of the day")
        await call.activity(False, 5.1)
        await call.until(12)

    yes = "question\nEN: Yes, it works on phones.\nVI: Có."
    call, _ = run(Model(yes, yes), script, always=True)
    [(at, say)] = call.of("show")
    assert say == "Yes, it works on phones." and at < 5  # while they still give the reason
    assert "outside most of the day" in call.model.asked[1].prompt and len(call.model.asked) == 2


def test_a_remark_about_half_a_question_is_never_shown() -> None:
    call = _asked_in_two_parts(
        SOON, "like this before?", "follow\nEN: Sure, go ahead.\nVI: Vâng.", BUILT
    )
    assert [say for _, say in call.of("show")] == ["Yes, I built one for a school."]


def test_an_early_answer_is_not_shown_when_the_last_words_turn_it_around() -> None:
    async def script(call: Call) -> None:
        await call.activity(True, 1)
        await call.until(3)
        times = {"start_ms": 1000, "end_ms": 3000, "stable": 0}
        text = "Could you do the first week"
        call.coach.on_event("system", Partial(seg=1, text=text, **times))
        await call.until(4)
        call.coach.on_event("system", Partial(seg=1, text=f"{text} for free?", **times))
        await call.activity(False, 4.1)
        await call.until(14)

    call, _ = run(Model("question\nEN: Yes, I could.\nVI: Có.", ANSWER), script, always=True)
    assert [say for _, say in call.of("show")] == [SAY]


def test_half_a_question_does_not_delay_the_answer_to_the_whole_one() -> None:
    """The last word can come after the pause, and several partials can come at once."""

    async def script(call: Call) -> None:
        def heard(text: str) -> None:
            msg = Partial(seg=1, text=text, start_ms=1000, end_ms=3000, stable=0)
            call.coach.on_event("system", msg)

        await call.activity(True, 1)
        await call.pauses(1, 3, "How long would the first version")
        await call.until(4.0)  # the pause was long enough for the end of a question
        for text in (
            "How long would the first version take without payment",
            "How long would the first version take without payment?",
        ):
            heard(text)
        await call.until(12)

    call, _ = run(Model(ANSWER, first_s=2.0), script, always=True)
    [(at, _)] = call.of("show")
    assert len(call.model.asked) == 2 and call.model.cancelled == 1
    assert at < 6.3 and not call.of("beside")


def test_an_answer_to_a_question_does_not_wait_until_a_remark_is_read() -> None:
    """Also when the model says by mistake that nobody waits for it."""

    async def script(call: Call) -> None:
        await call.says("system", 0, 2.0, STORY)
        await call.says("system", 4.0, 5.0, QUESTION)
        await call.until(14)

    answer = "follow\nEN: I can start in June.\nVI: Tháng Sáu."
    call, _ = run(Model(FOLLOW, answer), script, always=True)
    [(remark, _), (at, say)] = call.of("show")
    assert say == "I can start in June." and remark < 4 and at < remark + 4


def test_a_remark_does_not_take_the_place_of_an_open_answer() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2.0, QUESTION)
        await call.says("system", 7.0, 8.0, STORY)
        await call.until(14)

    call, _ = run(Model(ANSWER, FOLLOW), script, always=True)
    assert [say for _, say in call.of("show")] == [SAY]
    assert [text.split(" / ")[0] for _, text in call.of("beside")] == [
        f"{STORY} -> Which shop is the busiest?"
    ]


def test_an_answer_prepared_while_they_speak_appears_when_they_stop() -> None:
    async def script(call: Call) -> None:
        await call.partial("system", 0, 1.8, "So when can you start?")
        await call.says("system", 0, 2.0, "So when can you start?")
        await call.until(5)

    call, report = run(Model(ANSWER), script)
    # asked at 2.1, English at 2.9: only 0.1 s after the final at 2.8
    [(at, say)] = call.of("show")
    assert say == SAY and at <= 3.0
    assert [text for _, text in call.of("gist")] == ["Tháng Sáu tôi bắt đầu được."]
    assert len(call.model.asked) == 1 and report["counts"]["prepared"] == 1


def test_a_turn_that_changes_direction_is_answered_from_all_of_it() -> None:
    async def script(call: Call) -> None:
        await call.partial("system", 0, 1.8, "Can you start on Monday?")
        await call.partial("system", 0, 3.5, "Can you start on Monday? Or is June better")
        await call.says("system", 0, 4.0, "Can you start on Monday? Or is June better for you?")
        await call.until(8)

    call, _ = run(Model("question\nEN: Yes, Monday is fine.", ANSWER), script)
    assert [say for _, say in call.of("show")] == [SAY]
    assert "Or is June better for you?" in call.model.asked[-1].prompt


def test_nothing_appears_while_the_speaker_pauses_in_a_sentence() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "I want to ask you about the price, and")
        await call.partial("system", 3.0, 3.9, "about the date when")
        await call.until(4.5)
        assert not call.of("show")
        await call.says("system", 3.0, 5.0, "about the date when you can start.")
        await call.until(9)

    call, _ = run(Model(ANSWER), script)
    [(at, _)] = call.of("show")
    assert at >= 5.7  # 0.7 s of quiet after a sentence without a question mark


QUESTION = "When can you start?"


def test_the_pause_starts_the_request_and_the_final_does_not_repeat_it() -> None:
    async def script(call: Call) -> None:
        await call.activity(True, 1)
        await call.pauses(1, 3, QUESTION)
        await call.closes(1, 3, QUESTION)
        await call.until(12)

    call, _ = run(Model(ANSWER), script)
    [(at, _)] = call.of("show")
    assert at == 4.23  # the words are known at 3.4, and the English after 0.8 s
    assert len(call.model.asked) == 1

    call, _ = run(Model(ANSWER, first_s=0.0), script)
    [(at, _)] = call.of("show")
    assert 3.3 <= at <= 3.9  # not in a breath, however fast the model is
    assert len(call.model.asked) == 1  # the final comes before the suggestion here


def test_speech_after_a_breath_belongs_to_the_same_turn() -> None:
    whole = f"{QUESTION} We need somebody in May, is that possible?"

    async def script(call: Call) -> None:
        await call.activity(True, 1)
        await call.pauses(1, 3, QUESTION)
        await call.activity(True, 3.4)
        await call.partial("system", 1, 4.4, f"{QUESTION} We need somebody")
        assert not call.of("show")
        await call.pauses(1, 6, whole)
        await call.closes(1, 6, whole)
        await call.until(12)

    call, _ = run(Model(ANSWER), script)
    [(at, _)] = call.of("show")
    assert at >= 7 and whole in call.model.asked[-1].prompt


def test_words_that_follow_in_the_same_segment_do_not_ask_the_question_again() -> None:
    async def script(call: Call) -> None:
        await call.activity(True, 1)
        await call.pauses(1, 3, QUESTION)
        await call.until(5)  # it is on the screen, and the segment is still open
        await call.activity(True, 5)
        await call.pauses(1, 7, f"{QUESTION} My sister asked me.")
        await call.closes(1, 7, f"{QUESTION} My sister asked me.")
        await call.until(12)

    call, _ = run(Model(ANSWER), script)
    assert len(call.of("show")) == 1 and len(call.model.asked) == 1


def test_a_voice_without_words_does_not_hold_the_answer_back() -> None:
    async def script(call: Call) -> None:
        await call.activity(True, 1)
        await call.pauses(1, 3, QUESTION)
        await call.activity(True, 3.5)  # a cough, then music
        await call.until(12)

    call, _ = run(Model(ANSWER), script)
    [(at, _)] = call.of("show")
    assert at <= 6


def test_what_he_asks_for_does_not_wait_until_they_stop() -> None:
    async def script(call: Call) -> None:
        await call.partial("system", 0, 2, "We had a lot of rain here")
        call.coach.help()
        await call.partial("system", 0, 2.5, "We had a lot of rain here and the garden")
        await call.partial("system", 0, 3.5, "We had a lot of rain here and the garden is full of")

    call, _ = run(Model(ANSWER), script)
    [(at, _)] = call.of("show")
    assert at == 3.1


def test_a_question_right_after_his_answer_is_answered() -> None:
    """The final of his own words comes seconds after his voice has stopped."""

    async def script(call: Call) -> None:
        await call.activity(True, 1.0, "mic")
        await call.partial("mic", 1.0, 2.5, "Support is eighty dollars per month")
        await call.activity(False, 3.0, "mic")
        await call.activity(True, 3.8)
        await call.pauses(3.8, 4.8, "When could you start")
        await call.until(8)

    call, _ = run(Model(ANSWER), script, always=True)
    [(at, text)] = call.of("show")
    assert text == SAY and at < 6.5


def test_nothing_new_appears_once_the_user_speaks() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "When can you start?")
        await call.partial("mic", 2.4, 2.9, "Well, I think that")  # before the answer is there
        await call.says("mic", 2.4, 6, "Well, I think that June would work.")
        await call.until(12)

    call, _ = run(Model(ANSWER, first_s=1.0), script)
    assert not call.of("show")
    assert call.model.cancelled == 1


def test_an_answer_waits_until_his_first_words_are_recognised() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "When can you start?")
        await call.activity(True, 2.5, "mic")
        await call.partial("mic", 2.5, 3.6, "I can start in June")
        await call.until(12)

    call, _ = run(Model(ANSWER), script)
    assert not call.of("show")


@pytest.mark.parametrize("cough", [0.3, 9])  # short, or a noise that does not end
def test_a_sound_without_words_delays_the_answer_only_shortly(cough: float) -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "When can you start?")
        await call.activity(True, 3.2, "mic")
        await call.activity(False, 3.2 + cough, "mic")
        await call.until(12)

    call, _ = run(Model(ANSWER), script)
    [(at, _)] = call.of("show")
    assert at == pytest.approx(min(3.2 + cough + 0.43, 3.2 + 0.15 + 1.5), abs=0.05)


def test_a_suggestion_stays_while_it_is_read_aloud_and_then_leaves() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "When can you start?")
        await call.says("mic", 4, 4.4, "Mm-hm, okay.")  # an acknowledgement changes nothing
        for end in (6, 7, 8, 9, 10):
            await call.partial("mic", 5, end, "I can start in June, " + "maybe " * end)
        await call.says("mic", 5, 11, "I can start in June, maybe earlier.")
        await call.until(20)

    call, _ = run(Model(ANSWER), script)
    [(at, _)] = call.of("hide")
    assert 11 < at <= 13.5  # the final comes at 11.8, nothing more is said for 1.5 s


def test_a_suggestion_leaves_when_they_move_on() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "When can you start?")
        await call.partial("system", 6, 7, "Anyway, let me first")
        assert not call.of("hide")
        await call.partial("system", 6, 9, "Anyway, let me first tell you about the garden here")
        await call.until(9.5)

    call, _ = run(Model(ANSWER, "silent"), script)
    assert len(call.of("hide")) == 1 and call.of("hide")[0][0] <= 9.5


def test_a_second_question_replaces_the_first_one() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "When can you start?")
        await call.says("system", 6, 8, "And what is your rate?")
        await call.until(11)

    second = "question\nEN: My rate is forty-five dollars."
    call, _ = run(Model(ANSWER, second), script)
    steps = [(what, text) for _, what, text in call.screen if what in ("show", "hide")]
    assert steps[:3] == [("show", SAY), ("hide", ""), ("show", "My rate is forty-five dollars.")]
    assert SAY in call.model.asked[1].prompt  # so that it is not repeated


def test_the_same_question_later_is_answered_again_but_not_while_it_is_answered() -> None:
    async def script(call: Call) -> None:
        for start in (0, 6, 60):  # the second time the suggestion is still there
            await call.says("system", start, start + 2, "When can you start?")
        await call.until(65)

    call, _ = run(Model(ANSWER), script)
    assert [at for at, _ in call.of("show")] == [3.63, 63.63]


def test_a_forgotten_suggestion_leaves_after_thirty_seconds() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "When can you start?")
        await call.until(60)

    call, _ = run(Model(ANSWER), script)
    [(shown, _)], [(gone, _)] = call.of("show"), call.of("hide")
    assert gone - shown == pytest.approx(30)


def test_a_rejected_answer_shows_the_safe_line_with_its_own_meaning() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "What is the lowest you can do?")
        await call.until(6)

    leak = "question\nEN: I can go down to forty dollars.\nVI: Tôi giảm còn 40 đô được."
    call, report = run(Model(leak), script)
    [(_, say)] = call.of("show")
    assert say == "Let me check that, and I'll come back to you."
    assert {text for _, text in call.of("gist")} == {"Để tôi kiểm tra rồi báo lại."}
    assert report["counts"]["rejected: a figure without a source"] == 1


def test_a_meaning_with_an_unknown_figure_is_left_out() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "When can you start?")
        await call.until(6)

    call, _ = run(Model(f"question\nEN: {SAY}\nVI: Tháng Sáu, giá thấp nhất 40 đô."), script)
    assert call.of("show") and not any(text for _, text in call.of("gist"))


def test_an_answer_that_comes_too_late_is_not_shown() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "When can you start?")
        await call.until(20)

    call, _ = run(Model(ANSWER, first_s=4.3), script)
    assert not call.of("show")


def test_a_failure_is_shown_and_the_next_turn_works_again() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "When can you start?")
        await call.until(10)
        assert not call.of("show") and call.of("notice")[-1][1]
        await call.says("system", 11, 13, "Sorry, when can you start?")
        await call.until(18)

    down = ModelError("no connection")
    call, _ = run(Model(down, down, ANSWER), script)
    assert [say for _, say in call.of("show")] == [SAY]
    assert call.of("notice")[-1][1] == ""


def test_the_hourly_limit_is_said_once_and_ends_after_an_hour() -> None:
    async def script(call: Call) -> None:
        for turn in range(3):
            start = 40 * turn
            await call.says("system", start, start + 2, "When can you start?")
        await call.says("system", 3700, 3702, "When can you start?")
        await call.until(3710)

    call, _ = run(Model(ANSWER), script, per_hour=1)
    assert [at for at, _ in call.of("show")] == [3.63, 3703.63]
    assert len([text for _, text in call.of("notice") if "limit" in text]) == 1


def test_help_answers_a_statement_and_again_gives_other_ways() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 4, "We had a lot of rain here.")
        await call.until(10)
        assert not call.model.asked  # nothing to answer
        for at in (10, 13, 16, 19):
            await call.until(at)
            call.coach.help()
        await call.until(22)

    says = ["Oh, I hope it gets better.", "I hope it stops.", "Is it still raining?", "No, sorry."]
    call, _ = run(Model(*(f"question\nEN: {say}" for say in says)), script)
    assert [say for _, say in call.of("show")] == says
    assert len(call.of("hide")) == 4  # each one leaves once, the last with the session
    asked = [request.prompt for request in call.model.asked]
    assert all("a lot of rain" in prompt for prompt in asked)
    tasks = [prompt.rsplit("Task: ", 1)[1] for prompt in asked]
    assert tasks == ["help", "shorter", "ask back", "decline"]
    assert call.of("notice")[-1][1] == ""


def test_help_is_shown_while_he_speaks_and_stays_until_he_has_said_it() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "When can you start?")
        await call.partial("mic", 2.2, 3, "Well, let me")
        call.coach.help()  # at 3.3, he is stuck in the middle of his words
        await call.says("mic", 2.2, 3.2, "Well, let me think.")
        await call.until(9)
        assert not call.of("hide")
        await call.says("mic", 9, 11, "I can start in June.")
        await call.until(16)

    call, _ = run(Model(ANSWER), script)
    assert [at for at, _ in call.of("show")] == [4.1]
    assert [at for at, _ in call.of("hide")] == [13.3]


def test_help_without_an_answer_says_so() -> None:
    async def script(call: Call) -> None:
        call.coach.help()
        assert "nobody" in call.of("notice")[-1][1]
        await call.says("system", 0, 2, "It rained.")
        call.coach.help()
        await call.until(8)

    call, _ = run(Model("silent"), script)
    assert "gave no words" in call.of("notice")[-1][1]


def test_a_model_that_declines_is_counted_and_its_text_never_shown() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "When can you start?")
        await call.until(8)
        call.coach.help()
        await call.until(12)

    call, report = run(Model("I'm sorry, I can't help with that."), script)
    assert not call.of("show")
    assert report["counts"]["no_answer"] == 2
    assert "gave no words" in call.of("notice")[-1][1]


def test_an_unfinished_answer_is_asked_for_once_more() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "When can you start?")
        await call.until(8)

    call, _ = run(Model("question", ANSWER), script)
    assert [say for _, say in call.of("show")] == [SAY]
    call, report = run(Model("question"), script)
    assert not call.of("show")
    assert len(call.model.asked) == 2 and report["counts"]["incomplete"] == 1


def test_his_own_words_are_put_into_english_with_his_figures() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 2, "Can you make it cheaper?")
        await call.until(4)
        call.coach.say_in_english("không giảm được, nhưng mình bớt 15 phần trăm nếu trả trước")
        await call.says("system", 4, 5, "What do you think?")  # does not stop his request
        await call.until(20)

    say = "I can't lower the price. But I can give you 15 percent off if you pay in advance."
    answer = f"question\nEN: {say}\nVI: Mình không giảm được giá, nhưng bớt 15%."
    call, _ = run(Model("silent", answer, ANSWER), script)
    # The answer to the question after it waits until he has had time to read his own words
    assert call.of("show") == [(4.8, say), (14.8, SAY)]
    assert "15 phần trăm" in call.model.asked[1].prompt


def test_a_copilot_session_captures_the_microphone_and_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured = []
    said: list[str] = []

    def sources(config: Config, *_: object) -> list[AudioSource]:
        captured.append(config.mic)
        raise AudioError("stop here")

    monkeypatch.setattr(headless, "session_sources", sources)
    monkeypatch.setattr(headless.ConsolePrinter, "on_status", lambda self, text: said.append(text))
    path = write_config(tmp_path)
    for enabled in (True, False):
        said.clear()
        config = load_config(path, {"copilot.enabled": enabled})
        headless.run_headless(config, path, None, False, None)
        assert any("microphone is captured" in text for text in said) == enabled
    assert captured == [True, False]


def test_the_request_has_the_right_terms_and_what_was_said_long_ago() -> None:
    async def script(call: Call) -> None:
        await call.says("system", 0, 4, "The ship leaves on the ninth of March.")
        for i in range(60):
            await call.says("system", 10 + 10 * i, 18 + 10 * i, "The garden is nice. " * 5)
        await call.says("system", 700, 703, "When does the cough car ship leave?")
        await call.until(710)

    notes = Notes("## Terms\nKafka (cough car)")
    model = Model(ANSWER)
    run(model, script, notes=notes)
    asked = model.asked[-1].prompt
    [earlier] = re.findall(r"<earlier_in_the_call>\n(.*?)\n</earlier", asked, re.DOTALL)
    assert earlier == "Them: The ship leaves on the ninth of March."
    assert "Them: When does the Kafka ship leave?" in asked
