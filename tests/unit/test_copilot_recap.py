"""The recap: what a model may write into it, and what stays out."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from support import copilot_config

from live_interpreter.client.copilot import recap
from live_interpreter.client.copilot.models import Gateway, ModelError, ModelRequest
from live_interpreter.client.copilot.models.base import OnText, TextModel
from live_interpreter.client.copilot.notes import parse
from live_interpreter.client.copilot.recap import DECISION, MINE, QUESTION, THEIRS, Recap
from live_interpreter.client.transcript.history import write_exports
from live_interpreter.client.transcript.journal import SessionWriter
from live_interpreter.client.transcript.model import (
    EngineRecord,
    Segment,
    SegmentRecord,
    SessionInfo,
    Transcript,
)
from live_interpreter.config import load_config

CALL = """\
them: Hi Minh, Ruth here from Alder Fitness.
me: Hi Ruth.
them: Can you send us the estimate by Friday?
me: Yes, I can do that.
them: Great. The price was eleven thousand dollars, right?
me: Yes, that is right.
them: Good, we take it. I'll send you the logo tomorrow.
them: Does it run on post grass sequel?
me: I have to look."""
NOTES = "Price: 11,000 dollars. Database: PostgreSQL.\n(private) My lowest price is 9,500 dollars."


class Model(TextModel):
    def __init__(self, *answers: str, recipient: str | None = "Cloud") -> None:
        self.recipient = recipient
        self.answers = list(answers)
        self.asked: list[ModelRequest] = []

    async def warm_up(self, system: str) -> None:
        pass

    async def ask(self, request: ModelRequest, on_text: OnText | None = None) -> str:
        self.asked.append(request)
        return self.answers.pop(0) if self.answers else ""

    async def aclose(self) -> None:
        pass


def transcript(call: str = CALL, sources: tuple[str, ...] = ("system", "mic")) -> Transcript:
    segments = []
    for i, row in enumerate(call.splitlines()):
        who, text = row.split(": ", 1)
        source = "mic" if who == "me" else "system"
        segments.append(Segment(i + 1, source, i * 10_000, i * 10_000 + 4000, text, None, None))
    start = datetime(2026, 12, 26, 10).astimezone()
    info = SessionInfo("20261226-100000-abcd", "A call", start, start + timedelta(minutes=5))
    info.sources = [{"source": source} for source in sources]
    return Transcript(info, segments, [], [])


def written(model: Model, call: Transcript | None = None) -> Recap:
    public = parse(NOTES).public
    return asyncio.run(recap.write(Gateway(model, 100), call or transcript(), public))


def texts(found: Recap, kind: str) -> list[str]:
    return [point.text for point in found.of(kind)]


def test_points_keep_their_place_in_the_call_and_make_the_message() -> None:
    model = Model(
        "WITH [1] Ruth\nSUMMARY [1, 5] The app for Alder Fitness was agreed.\n"
        "DECISION [5-7] The price is 11,000 dollars.\nME [3, 4] Send the estimate by Friday.\n"
        "THEM [7] Send the logo tomorrow.\nQUESTION [8] Does it run on PostgreSQL?"
    )
    found = written(model)
    assert found.left_out == 0
    text = recap.markdown(found, transcript())
    assert (
        "- Send the estimate by Friday.\n\n"
        "  > [00:00:20] Them: Can you send us the estimate by Friday?\n\n"
        "  > [00:00:30] Me: Yes, I can do that.\n"
    ) in text
    # the words as they were recognised, although the model read the right term
    assert "Them: Does it run on post grass sequel?" in text
    assert "8 Them: Does it run on PostgreSQL?" in model.asked[0].prompt
    assert found.message().startswith("Hi Ruth,\n\nThank you")
    assert "I will:\n- Send the estimate by Friday.\n\nFrom your side:\n- Send the logo" in text


def test_an_answer_that_the_model_writes_twice_counts_once() -> None:
    answer = "ME [3, 4] Send the estimate by Friday.\nTHEM [7] Send the logo tomorrow."
    found = written(Model(f"{answer}\n\n{answer}"))
    assert found.message().count("- ") == 2


@pytest.mark.parametrize(
    "line",
    [
        "DECISION [99] They take it.",  # no such place in the call
        "DECISION [7, 99] They take it.",
        "DECISION They take it.",
        "DECISION [1-40] They take it.",  # half the call
        "DECISION [5] The price is 12,000 dollars.",
        "ME [3, 4] Send the estimate by Monday.",
        "THEM [7] Send the logo to Sofia tomorrow.",
        "ME [7] Send the logo tomorrow.",  # the other side said it
        "THEM [4] Send the estimate.",
        "THEM [7] Send the logo to Me.",
    ],
)
def test_a_point_that_the_call_does_not_support_is_left_out_and_counted(line: str) -> None:
    found = written(Model(line))
    assert not found.points and found.left_out == 1
    assert "1 point was left out" in recap.markdown(found, transcript())
    assert "estimate" not in found.message() and "logo" not in found.message()


@pytest.mark.parametrize("answer", ["", "DECISION [1] None.", "DECISION: No decision was made."])
def test_nothing_is_said_when_nothing_was_decided(answer: str) -> None:
    found = written(Model(answer))
    assert not found.points and not found.left_out
    assert "## Decisions\n\nNo decision was found." in recap.markdown(found, transcript())


@pytest.mark.parametrize(("name", "used"), [("Ruth", True), ("Minh", False), ("Them", False)])
def test_the_message_never_greets_himself(name: str, used: bool) -> None:
    found = written(Model(f"WITH [1] {name}"))
    assert found.message().startswith(f"Hi {name}," if used else "Hi,")
    assert not found.left_out


def test_private_notes_reach_neither_the_model_nor_the_message() -> None:
    model = Model("DECISION [5] The lowest price is 9,500 dollars.")
    found = written(model)
    assert "9,500" not in found.message() and found.left_out == 1
    assert "lowest" not in model.asked[0].prompt + model.asked[0].system


def test_loudspeakers_make_no_promises_for_him() -> None:
    call = transcript()
    heard = "Good, we take it. I'll send you the logo"
    call.segments.insert(7, Segment(10, "mic", 60_500, 64_500, heard, None, None))
    model = Model("")
    written(model, call)
    assert "Me: Good, we take it" not in model.asked[0].prompt


def test_a_long_call_is_read_in_parts_by_a_model_on_this_mac() -> None:
    rows = [f"them: The garden number {i} is green, and we like it very much." for i in range(300)]
    rows[10] = "them: How much is it?"
    rows[200] = "me: It is forty dollars, and I'll send the invoice."
    call = transcript("\n".join(rows))

    class Reader(Model):
        async def ask(self, request: ModelRequest, on_text: OnText | None = None) -> str:
            self.asked.append(request)
            lines = request.prompt.splitlines()
            number = {text: line.split()[0] for line in lines for text in rows if text[6:] in line}
            question, answer = number.get(rows[10]), number.get(rows[200])
            if question and answer:
                return f"ME [{answer}] Send the invoice.\nSUMMARY [{question}, {answer}] A price."
            return (
                f"QUESTION [{question}] How much is it?"
                if question
                else (f"ME [{answer}] Send the invoice." if answer else "")
            )

    model = Reader(recipient=None)
    found = written(model, call)
    assert len(model.asked) >= 4
    assert all(len(request.prompt) < recap.ROOM_LOCAL + 200 for request in model.asked)
    # the answer came in a later part, so the question is not open any more
    assert not texts(found, QUESTION) and texts(found, MINE) == ["Send the invoice."]


def create(config: Path, directory: Path) -> Path:
    return asyncio.run(recap.create(load_config(config), directory, parse(NOTES)))


def saved(tmp_path: Path, *records: EngineRecord) -> Path:
    call = transcript()
    writer = SessionWriter(tmp_path / "data" / "sessions", call.session)
    for record in records:
        writer.append(record)
    for s in call.segments:
        writer.append(SegmentRecord(s.id, s.source, s.start_ms, s.end_ms, s.text))
    assert call.session.ended_at
    writer.finish(call.session.ended_at)
    write_exports(writer.directory)
    return writer.directory


def test_a_failing_model_leaves_the_session_as_it_was(tmp_path: Path) -> None:
    directory = saved(tmp_path)
    before = {path.name: path.read_bytes() for path in directory.iterdir()}
    with pytest.raises(ModelError):
        create(copilot_config(tmp_path, "crash"), directory)
    assert {path.name: path.read_bytes() for path in directory.iterdir()} == before
    assert create(copilot_config(tmp_path, "ok"), directory).is_file()
    assert recap.message(directory).startswith("Hi,")


def test_a_call_of_the_app_uses_the_model_of_the_app(tmp_path: Path) -> None:
    directory = saved(tmp_path, EngineRecord(0, "app", "live", "Apple", "stub"))
    path = copilot_config(tmp_path, "ok")
    path.write_text(path.read_text().replace("[copilot]\nmodel", "[live]\nsuggest"))
    assert create(path, directory).is_file()  # the model of the terminal needs a server here


def test_his_missing_microphone_is_named() -> None:
    call = transcript(sources=("system",))
    assert "Your microphone was not captured" in recap.markdown(Recap((), 0), call)
    assert "microphone" not in recap.markdown(Recap((), 0), transcript())


def test_kinds_of_points_have_a_place() -> None:
    found = written(Model("**DECISION** [7]: The offer is taken.\n- THEM [7] Send the logo."))
    assert texts(found, DECISION) == ["The offer is taken."]
    assert texts(found, THEIRS) == ["Send the logo."]
