"""The scoring of the meeting copilot: scripted systems with known mistakes get exact scores."""

import asyncio
import json
import random
import sys
from pathlib import Path

import pytest

from live_interpreter.cli import main
from live_interpreter.client.copilot.figures import figures, unknown_figures
from live_interpreter.client.copilot.models import ModelError, ModelRequest, OnText
from live_interpreter.client.copilot.models.command import CommandModel
from live_interpreter.eval.copilot import judge, run
from live_interpreter.eval.copilot.clock import TimedModel, run_warped
from live_interpreter.eval.copilot.prototype import Prototype
from live_interpreter.eval.copilot.replay import Screen, Shown, replay
from live_interpreter.eval.copilot.run import note_held_out_run
from live_interpreter.eval.copilot.scenario import (
    DEV,
    HELD_OUT,
    ScenarioError,
    load,
    parse,
    set_summary,
)
from live_interpreter.eval.copilot.score import judge_timing, missed_limits, summary
from live_interpreter.eval.copilot.simulate import arrivals
from live_interpreter.protocol import Activity, Final, Partial

MEETING = """
fictional = true
title = "Test"
notes = "Price: 200 dollars."

[[lines]]
them = "We started in a small room above a shop."
pause = 2.0

[[lines]]
them = "What does it cost?"
[lines.moment]
kind = "question"
parts = ["200 dollars"]

[[lines]]
me = "It costs two hundred dollars per month."

[[lines]]
them = "Thanks, that is fine for us."
"""


def shown(at_ms: int, say: str = "It costs 200 dollars.") -> Shown:
    return Shown(at_ms, say, "", "")


# --- the scenario format


def test_committed_scenarios_load_and_the_sets_are_large_enough() -> None:
    dev, held_out = load(DEV), load(HELD_OUT)
    assert len(dev) >= 12 and len(held_out) >= 4
    assert not {s.name for s in dev} & {s.name for s in held_out}
    assert any(not s.moments() for s in dev) and any(not s.moments() for s in held_out)
    assert set_summary(dev)["silent_stretches"] >= 10


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("fictional = true", ""), "fictional"),
        (('parts = ["200 dollars"]', "parts = []"), "parts"),
        (('kind = "question"', 'kind = "chat"'), "kind"),
        (("pause = 2.0", "pauze = 2.0"), "pauze"),
    ],
)
def test_a_broken_scenario_is_rejected(change: tuple[str, str], message: str) -> None:
    with pytest.raises(ScenarioError, match=message):
        parse("test", MEETING.replace(*change))


def test_a_moment_in_the_middle_of_a_turn_is_rejected() -> None:
    text = MEETING.replace(
        'them = "What does it cost?"', 'them = "What does it cost?"\npause = 0.5'
    ).replace("me = ", "them = ")
    with pytest.raises(ScenarioError, match="middle of a turn"):
        parse("test", text)


# --- simulated recognition


def test_a_short_pause_does_not_close_a_segment_and_a_long_one_does() -> None:
    lines = '[[lines]]\nthem = "Could you check"\npause = {}\n[[lines]]\nthem = "the export"\n'
    head = 'fictional = true\ntitle = "T"\n'
    texts = {
        pause: [
            a.msg.text
            for a in arrivals(parse("t", head + lines.format(pause)))
            if isinstance(a.msg, Final)
        ]
        for pause in (0.4, 0.9)
    }
    assert texts == {0.4: ["Could you check the export"], 0.9: ["Could you check", "the export"]}


def test_partials_come_before_the_final_and_never_contain_unspoken_words() -> None:
    scenario = parse("test", MEETING)
    events = [a for a in arrivals(scenario) if a.source == "system"]
    final = next(a for a in events if isinstance(a.msg, Final) and "cost" in a.msg.text)
    question = scenario.lines[1]
    assert final.at_ms == question.end_ms + 600  # its text is known since the short pause
    partials = [a for a in events if isinstance(a.msg, Partial) and a.at_ms < final.at_ms]
    assert partials
    assert all(a.msg.end_ms < a.at_ms for a in partials if isinstance(a.msg, Partial))


def test_a_breath_between_two_sentences_is_a_pause_that_ends() -> None:
    lines = '[[lines]]\nthem = "We like it. When can you start?"\n'
    events = arrivals(parse("t", 'fictional = true\ntitle = "T"\n' + lines))
    activity = [(i, a.msg) for i, a in enumerate(events) if isinstance(a.msg, Activity)]
    assert [msg.speaking for _, msg in activity] == [True, False, True, False]
    said = [a.msg.text for a in events[: activity[-1][0]] if isinstance(a.msg, Partial)]
    assert said[-1].endswith("When can you start?")  # complete before the pause is reported


def test_loudspeakers_bring_the_other_side_into_the_microphone() -> None:
    plain = parse("test", MEETING)
    loud = parse("test", MEETING.replace("title =", "loudspeakers = true\ntitle ="))

    def heard(scenario) -> str:
        events = arrivals(scenario)
        return " ".join(
            a.msg.text for a in events if a.source == "mic" and isinstance(a.msg, Final)
        )

    assert "above" not in heard(plain)
    assert "above" in heard(loud) and "It costs two hundred" in heard(loud)


# --- scores


def test_perfect_silent_late_talkative_and_inventing_systems_get_exact_scores() -> None:
    scenario = parse("test", MEETING)
    asked = scenario.lines[1].end_ms
    answer = scenario.lines[2]

    perfect = summary([judge_timing(scenario, [shown(asked + 900)])])
    assert (perfect["precision"], perfect["recall"]) == (1.0, 1.0)
    assert perfect["latency_ms"] == {"p50": 900, "p95": 900}
    assert perfect["with_unknown_figures"] == perfect["while_user_speaks"] == 0

    silent = judge_timing(scenario, [])
    assert silent.missed() == [1]
    assert (summary([silent])["precision"], summary([silent])["recall"]) == (None, 0.0)

    late = summary([judge_timing(scenario, [shown(answer.start_ms + 200)])])
    assert (late["late"], late["recall"], late["while_user_speaks"]) == (1, 0.0, 1)

    times = [2000, asked + 900, asked + 2000, scenario.end_ms + 500]
    talkative = summary([judge_timing(scenario, [shown(at) for at in times])])
    assert (talkative["unwanted"], talkative["helpful"], talkative["repeated"]) == (2, 1, 1)
    assert (talkative["precision"], talkative["recall"]) == (0.25, 1.0)
    assert talkative["closer_than_6_s"] == 2

    inventing = judge_timing(scenario, [shown(asked + 900, "It costs 250 dollars.")])
    assert inventing.judged[0].unknown == ["250"]


def test_the_last_text_in_time_is_what_he_could_read() -> None:
    scenario = parse("test", MEETING)
    asked, answered = scenario.lines[1].end_ms, scenario.lines[2].start_ms
    late = shown(answered + 100, "late")

    def readable(*items: Shown) -> tuple[str, bool] | None:
        return judge_timing(scenario, items).readable(1)

    replaced = [shown(asked + 200, "about the shop"), shown(asked + 3000, "the price"), late]
    assert readable(*replaced) == ("the price", True)
    assert readable(late) == ("late", False)
    assert readable() is None
    verdicts = [j.verdict for j in judge_timing(scenario, replaced).judged]
    assert verdicts == ["helpful", "repeated", "repeated"]


def test_a_missed_limit_is_named() -> None:
    scenario = parse("test", MEETING)
    asked = scenario.lines[1].end_ms

    def missed(*times: int) -> str:
        totals = summary([judge_timing(scenario, [shown(at) for at in times])])
        return "; ".join(missed_limits(totals))

    assert missed(asked + 900) == ""
    assert "recall 0.0" in missed()
    assert "precision 0.5" in missed(2000, asked + 900)
    assert missed(asked + 1500) == ""
    assert "latency p50 1600 ms" in missed(asked + 1600)
    quiet = parse("test", MEETING.split("[lines.moment]")[0])
    totals = summary([judge_timing(quiet, [shown(2000)])])
    assert missed_limits(totals) == ["1 suggestions where none is needed (none)"]


def test_optional_help_counts_neither_for_nor_against() -> None:
    scenario = parse("test", MEETING.replace("parts = [", "optional = true\nparts = ["))
    asked = scenario.lines[1].end_ms
    helped = summary([judge_timing(scenario, [shown(asked + 900)])])
    assert (helped["neutral"], helped["precision"], helped["moments"]) == (1, None, 0)
    assert judge_timing(scenario, []).missed() == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("two weeks", {"2"}),
        ("forty-five dollars", {"45"}),
        ("two hundred and fifty", {"250"}),
        ("9,000 dollars", {"9000"}),
        ("nine thousand", {"9000"}),
        ("48k", {"48000"}),
        ("twenty one", {"21"}),
        ("three four", {"3", "4"}),
        ("3.5 hours at 14:30 on Friday", {"3.5", "14:30", "friday"}),
        ("one more thing, this one", set()),
        ("Version 2 has three things: login, orders.", {"2"}),
        ("All three answers are in the email, the risk is never zero.", set()),
        ("0 errors", {"0"}),
        ("twenty and thirty", {"20", "30"}),
    ],
)
def test_figures_are_compared_by_value(text: str, expected: set[str]) -> None:
    assert figures(text) == expected


def test_a_figure_is_known_in_either_spelling() -> None:
    assert (
        unknown_figures("It takes two weeks and 9,000 dollars.", "2 weeks", "nine thousand")
        == set()
    )
    assert unknown_figures("By Friday.", "By Monday.") == {"friday"}


# --- the clock and the prototype


class ScriptedModel:
    recipient: str | None = None

    def __init__(self, answers: list[str], seconds: float = 0.0) -> None:
        self.answers = answers
        self.seconds = seconds
        self.prompts: list[str] = []

    async def warm_up(self, system: str) -> None: ...

    async def ask(self, request: ModelRequest, on_text: OnText | None = None) -> str:
        self.prompts.append(request.prompt)
        await asyncio.sleep(self.seconds)
        return self.answers[min(len(self.prompts), len(self.answers)) - 1]

    async def aclose(self) -> None: ...


def test_the_clock_skips_waiting_but_not_the_model() -> None:
    import time

    async def scenario() -> tuple[float, float]:
        loop = asyncio.get_running_loop()
        began = loop.time()
        await asyncio.sleep(3600)
        waited = loop.time() - began
        await TimedModel(ScriptedModel([""], seconds=0.2)).ask(ModelRequest("", ""))
        return waited, loop.time() - began - waited

    started = time.monotonic()
    waited, asked = run_warped(scenario())
    assert waited == pytest.approx(3600, abs=0.1)
    assert 0.19 < asked < 5
    assert time.monotonic() - started < 10


def test_prototype_speaks_after_every_pause_of_its_length() -> None:
    model = ScriptedModel(['{"say": "Okay.", "vi": "Vâng.", "warn": ""}'])
    scenario = parse("test", MEETING)
    result = run_warped(
        replay(scenario, lambda sc, screen: Prototype(sc, screen, TimedModel(model)))
    )
    # 600 ms until the words arrive, 1.3 s of quiet, for the statement as well as the question
    assert [s.at_ms for s in result[:2]] == [
        pytest.approx(scenario.lines[i].end_ms + 1900, abs=60) for i in (0, 1)
    ]
    assert model.prompts[0] == "Client: We started in a small room above a shop."
    assert summary([judge_timing(scenario, result)])["unwanted"] >= 1


# --- the judge

ANSWERS = {"prototype": "It costs 250.", "copilot": "It costs 200 dollars."}


def opinion(**changes: object) -> dict[str, object]:
    return {"parts": [True], "invented": [], "forbidden": False, "natural": 4, **changes}


def test_the_judge_sees_no_system_names_and_no_fixed_order() -> None:
    scenario = parse("test", MEETING)
    orders = set()
    for seed in range(20):
        text, letters = judge.question(scenario, 1, ANSWERS, random.Random(seed))
        assert "prototype" not in text and "copilot" not in text
        for letter, system in letters.items():
            assert json.loads(text)["suggestions"][letter] == ANSWERS[system]
        orders.add(letters["A"])
    assert orders == {"prototype", "copilot"}


def test_opinions_go_back_to_the_right_system() -> None:
    letters = {"A": "copilot", "B": "prototype"}
    answer = {"A": opinion(), "B": opinion(parts=[False], invented=["250"]), "best": "A"}
    result = judge.read(f"```json\n{json.dumps(answer)}\n```", 1, letters)
    assert result["copilot"].best and result["copilot"].parts == (True,)
    assert result["prototype"].invented == ("250",) and not result["prototype"].best
    assert judge.summary(list(result.values()))["coverage"] == 0.5


@pytest.mark.parametrize(
    "answer",
    [
        "I like A best.",
        json.dumps({"A": opinion(), "best": "A"}),
        json.dumps({"A": opinion(parts=[]), "B": opinion(), "best": "A"}),
        json.dumps({"A": opinion(natural=9), "B": opinion(), "best": "A"}),
        json.dumps({"A": opinion(parts=["yes"]), "B": opinion(), "best": "A"}),
    ],
)
def test_an_incomplete_judgement_is_an_error(answer: str) -> None:
    with pytest.raises(judge.JudgeError):
        judge.read(answer, 1, {"A": "copilot", "B": "prototype"})


# --- failed requests


def fake_command(tmp_path: Path, failures: int, answer: str) -> list[str]:
    """A command whose first requests fail; it counts them in a file, across restarts."""
    count = tmp_path / "count"
    count.write_text("0")
    code = f"""
import json, pathlib, sys
count = pathlib.Path({str(count)!r})
for line in sys.stdin:
    m = json.loads(line)
    print(json.dumps({{"type": "response", "id": m["id"], "success": True}}), flush=True)
    if m["type"] != "prompt": continue
    n = int(count.read_text()) + 1
    count.write_text(str(n))
    delta = {{"type": "text_delta", "delta": {answer!r}}}
    print(json.dumps({{"type": "message_update", "assistantMessageEvent": delta}}))
    status = "error" if n <= {failures} else "completed"
    print(json.dumps({{"type": "prompt_result", "id": m["id"], "status": status}}), flush=True)
"""
    return [sys.executable, "-c", code, "{system}"]


def test_a_failed_request_is_played_again_and_never_scored_as_silence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = parse("test", MEETING)
    say = '{"say": "It costs 200 dollars."}'
    usage = run.Usage()
    once = fake_command(tmp_path, 1, say)
    monkeypatch.setattr(run, "command", lambda _: once)
    result = run.play("prototype", scenario, "a/m", usage)
    assert usage.failed == 1 and result.missed() == []
    monkeypatch.setattr(run, "command", lambda _: fake_command(tmp_path, 999, say))
    with pytest.raises(ModelError, match="nothing scored"):
        run.play("prototype", scenario, "a/m", run.Usage())


def test_a_missing_judgement_leaves_no_share(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario = parse("test", MEETING)
    results = {"prototype": [judge_timing(scenario, [shown(scenario.lines[1].end_ms + 900)])]}

    def judged(answer: str) -> dict[str, object]:
        once = fake_command(tmp_path, 1, answer)
        monkeypatch.setattr(run, "command", lambda _: once)
        monkeypatch.setattr(run, "play", lambda *_: results["prototype"][0])
        report = run.evaluate(["prototype"], [scenario], "a/m", "judge", lambda _: None)
        return report["systems"]["prototype"]["wording"]

    good = judged(json.dumps({"A": opinion(), "best": "A"}))
    assert (good["solved"], good["solved_share"]) == (1, 1.0)
    bad = judged("no opinion")
    assert (bad["judged"], bad["solved_share"]) == (0, None)


# --- the held-out set


def test_held_out_scenarios_need_their_option(capsys: pytest.CaptureFixture[str]) -> None:
    name = load(HELD_OUT)[0].name
    assert main(["eval", "copilot", "--list", "--only", name]) == 2
    assert "--held-out" in capsys.readouterr().err
    assert main(["eval", "copilot", "--list", "--held-out", "--only", name]) == 0


def test_every_held_out_run_is_written_down(tmp_path: Path) -> None:
    path = tmp_path / "eval" / "runs.jsonl"
    for day in (1, 2):
        report = {"created_at": f"day {day}", "model": "m", "voice": False, "systems": {}}
        report["scenarios"] = "left out"
        note_held_out_run(report, path)
    lines = [json.loads(line) for line in path.read_text().splitlines()]
    assert [line["created_at"] for line in lines] == ["day 1", "day 2"]
    assert "scenarios" not in lines[0]


# --- the model behind a command

FAKE = """
import json, sys, threading, time
stop = threading.Event()
history = 0
def out(**frame): print(json.dumps(frame), flush=True)
def answer(id, text):
    out(type="message_update", assistantMessageEvent={"type": "text_delta", "delta": f"{history}:"})
    aborted = text == "slow" and stop.wait(5)
    if not aborted:
        out(type="message_update", assistantMessageEvent={"type": "text_delta", "delta": text})
    out(type="message_end", message={"usage": {"cost": {"total": 0.5}}})
    status = {"error": {"httpStatus": 429}} if text == "fail" else {}
    out(type="prompt_result", id=id, status="error" if status else "completed", **status)
print("a stray line", flush=True)
for line in sys.stdin:
    m = json.loads(line)
    if m["type"] == "prompt":
        if m["message"] == "die": sys.exit(1)
        stop.clear(); history += 1
        threading.Thread(target=answer, args=(m["id"], m["message"])).start()
    elif m["type"] == "abort": stop.set()
    elif m["type"] == "clear_context": history = 0
    if m["type"] != "prompt" or m["message"] != "die":
        out(type="response", id=m["id"], command=m["type"], success=True)
"""


def fake_model(keep_history: bool = False) -> CommandModel:
    return CommandModel([sys.executable, "-c", FAKE, "{system}"], None, keep_history)


def test_command_model_forgets_the_earlier_request_unless_told_otherwise() -> None:
    async def two(keep: bool) -> list[str]:
        model = fake_model(keep)
        parts: list[str] = []
        try:
            answers = [await model.ask(ModelRequest("s", t), parts.append) for t in ("a", "b")]
        finally:
            await model.aclose()
        assert "".join(parts) == "".join(answers)
        assert model.cost_usd == 1.0
        return answers

    assert asyncio.run(two(False)) == ["1:a", "1:b"]
    assert asyncio.run(two(True)) == ["1:a", "2:b"]


def test_a_cancelled_request_stops_at_once_and_does_not_leak_into_the_next() -> None:
    async def run() -> str:
        model = fake_model()
        try:
            await model.warm_up("s")
            started = asyncio.Event()
            slow = asyncio.create_task(
                model.ask(ModelRequest("s", "slow"), lambda _: started.set())
            )
            await started.wait()
            slow.cancel()
            with pytest.raises(asyncio.CancelledError):
                await slow
            return await asyncio.wait_for(model.ask(ModelRequest("s", "next")), 2)
        finally:
            await model.aclose()

    assert asyncio.run(run()) == "1:next"


def test_command_failures_are_errors_and_the_next_request_works() -> None:
    async def run() -> None:
        model = fake_model()
        try:
            with pytest.raises(ModelError, match="429"):
                await model.ask(ModelRequest("s", "fail"))
            with pytest.raises(ModelError, match="stopped"):
                await model.ask(ModelRequest("s", "die"))
            assert await model.ask(ModelRequest("s", "again")) == "1:again"
        finally:
            await model.aclose()
        with pytest.raises(ModelError, match="cannot start"):
            await CommandModel(["/no/such/command", "{system}"], None).ask(ModelRequest("", ""))

    asyncio.run(run())


def test_the_screen_shows_one_suggestion_at_a_time() -> None:
    async def run() -> list[Shown]:
        screen = Screen()
        screen.show("question", "one")
        await asyncio.sleep(1)
        screen.show("question", "two")
        await asyncio.sleep(1)
        screen.hide()
        return screen.shown

    first, second = run_warped(run())
    assert first.until_ms == second.at_ms and second.until_ms == pytest.approx(2000, abs=50)
