"""Runs systems on the scenarios, scores them, and lets a judge compare their wording."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from live_interpreter.client.copilot import notes, prompt
from live_interpreter.client.copilot.coach import Coach
from live_interpreter.client.copilot.models import Gateway, ModelError
from live_interpreter.client.copilot.models.base import TextModel
from live_interpreter.client.copilot.models.command import SYSTEM_FILE, CommandModel
from live_interpreter.client.copilot.models.factory import create_model
from live_interpreter.config import load_config

from . import judge, prototype, score, voice
from .clock import TimedModel, run_warped
from .replay import MakeSystem, Screen, replay
from .scenario import Scenario, set_summary

HELD_OUT_RUNS = Path("eval/copilot-held-out-runs.jsonl")
SEED = 7
ATTEMPTS = 3
UNLIMITED = 1_000_000  # requests per hour: the clock of a replay is not a real one


def command(model: str) -> list[str]:
    """A language model through the `omp` command, without tools, files or saved sessions."""
    return (
        ["omp", "--mode", "rpc", "--model", model, "--thinking", "off"]
        + ["--system-prompt", SYSTEM_FILE, "--no-tools", "--no-session", "--no-skills"]
        + ["--no-rules", "--no-context-files", "--no-extensions"]
    )


def _model(name: str, keep_history: bool = False) -> TextModel:
    """`provider/model` runs through `omp`; a plain name is a [models.<name>] table."""
    if "/" in name:
        return CommandModel(command(name), recipient=None, keep_history=keep_history)
    return create_model(load_config(), name)


@dataclass(frozen=True)
class SystemUnderTest:
    make: Callable[[TimedModel], MakeSystem]
    instructions: Callable[[Scenario], str]  # the model is started with them before the call
    keep_history: bool
    has_limits: bool = True
    declined: Callable[[str], bool] = lambda answer: False  # instead of words or silence


def _coach(model: TimedModel, always: bool = False) -> MakeSystem:
    def make(scenario: Scenario, screen: Screen) -> Coach:
        clock = asyncio.get_running_loop().time
        gateway = Gateway(model, UNLIMITED, clock)
        return Coach(gateway, notes.parse(scenario.notes), screen, always=always)

    return make


SYSTEMS = {
    "copilot": SystemUnderTest(
        _coach,
        lambda scenario: prompt.system(notes.parse(scenario.notes)),
        keep_history=False,
        declined=lambda answer: prompt.read(answer, complete=True).kind is None,
    ),
    # The same coach as in the app, which always has words for him
    "live": SystemUnderTest(
        lambda model: _coach(model, always=True),
        lambda scenario: prompt.system(notes.parse(scenario.notes), prompt.ALWAYS),
        keep_history=False,
        declined=lambda answer: prompt.read(answer, complete=True).kind is None,
    ),
    "prototype": SystemUnderTest(
        lambda model: lambda scenario, screen: prototype.Prototype(scenario, screen, model),
        prototype.instructions,
        keep_history=True,
        has_limits=False,  # it is the comparison, not the product
    ),
}


@dataclass
class Usage:
    requests: int = 0
    failed: int = 0
    declined: int = 0
    words_late: int = 0  # by voice: how often recognition fell behind, on a busy Mac
    cost_usd: float = 0.0


def _play_voice(scenario: Scenario, model: str, usage: Usage) -> score.Result:
    """The live app with spoken lines."""
    with TemporaryDirectory(prefix="li-eval-") as name:
        folder, models = Path(name), {}
        if "/" in model:
            table = {"kind": "command", "command": command(model), "recipient": "local"}
            model, models = "voice", {"voice": table}
        voice.app_config(folder, model, models)
        spoken, paths = voice.speak(scenario, folder)
        played = voice.replay(spoken, paths, folder)
        report = played.report.get("copilot", {})
        usage.requests += report.get("requests", 0)
        usage.failed += report.get("failed", 0)
        usage.words_late += played.log.count("words are late")
    return score.judge_timing(spoken, played.shown)


def play(
    name: str, scenario: Scenario, model: str, usage: Usage, spoken: bool = False
) -> score.Result:
    """Play one scenario. A failed request would look like silence, so the scenario is played
    again, and after the last attempt there is no result at all."""
    for _ in range(ATTEMPTS):
        failed = usage.failed
        if spoken:
            result = _play_voice(scenario, model, usage)
        else:
            result = _play_once(SYSTEMS[name], scenario, model, usage)
        if usage.failed == failed:
            return result
    raise ModelError(f"{scenario.name}: the model failed in {ATTEMPTS} attempts, nothing scored")


def _play_once(
    system: SystemUnderTest, scenario: Scenario, model: str, usage: Usage
) -> score.Result:
    async def run() -> score.Result:
        raw = _model(model, system.keep_history)
        timed = TimedModel(raw)
        try:
            await raw.warm_up(system.instructions(scenario))
            shown = await replay(scenario, system.make(timed))
        finally:
            usage.requests += timed.requests
            usage.failed += timed.failed
            usage.declined += sum(map(system.declined, timed.answers))
            usage.cost_usd += getattr(raw, "cost_usd", 0.0)  # only a command reports it
            await raw.aclose()
        return score.judge_timing(scenario, shown)

    return run_warped(run())


async def compare(
    model: str, results: dict[str, Sequence[score.Result]], usage: Usage
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Totals per system and the opinion on each moment. An unusable judgement is reported
    as a problem and counts for no system."""
    raw = CommandModel(command(model), recipient=None)
    opinions: dict[str, list[judge.Opinion]] = {name: [] for name in results}
    solved = dict.fromkeys(results, 0)
    details: list[dict[str, Any]] = []
    scenarios = [result.scenario for result in next(iter(results.values()))]
    moments = [(n, i, line) for n, s in enumerate(scenarios) for i, line in s.moments()]
    try:
        for number, index, line in moments:
            readable = {name: done[number].readable(index) for name, done in results.items()}
            answers = {name: found[0] for name, found in readable.items() if found}
            if not answers:
                continue
            entry: dict[str, Any] = {"scenario": scenarios[number].name, "line": index + 1}
            details.append(entry)
            judged: dict[str, judge.Opinion] = {}
            for _ in range(ATTEMPTS):
                usage.requests += 1
                try:
                    judged = await judge.judge(
                        raw, scenarios[number], index, answers, SEED + len(details)
                    )
                    entry.pop("problem", None)
                    break
                except (ModelError, judge.JudgeError) as exc:
                    usage.failed += 1
                    entry["problem"] = str(exc)
            for name, opinion in judged.items():
                opinions[name].append(opinion)
                entry[name] = asdict(opinion)
                found = readable[name]
                in_time = found is not None and found[1]
                if in_time and opinion.good and line.moment and not line.moment.optional:
                    solved[name] += 1
    finally:
        usage.cost_usd += raw.cost_usd
        await raw.aclose()
    totals = {name: judge.summary(items) for name, items in opinions.items()}
    for name, total in totals.items():
        total["solved"] = solved[name]
        if len(results) == 1:
            del total["best"]  # a choice needs two
    return totals, details


def evaluate(
    names: Sequence[str],
    scenarios: Sequence[Scenario],
    model: str,
    judge_model: str | None,
    progress: Callable[[str], None],
    spoken: bool = False,
) -> dict[str, Any]:
    usage, judge_usage = Usage(), Usage()
    results: dict[str, Sequence[score.Result]] = {}
    loads: list[float] = []
    for name in names:
        done = []
        for scenario in scenarios:
            loads.append(round(os.getloadavg()[0], 1))
            result = play(name, scenario, model, usage, spoken)
            done.append(result)
            progress(
                f"load {loads[-1]}  "
                f"{name}  {scenario.name}: {len(result.judged)} suggestions, "
                f"{len(result.missed())} of {len(scenario.moments())} moments without help"
            )
        results[name] = done
    report: dict[str, Any] = {
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "model": model,
        "voice": spoken,
        "judge_model": judge_model,
        "held_out": any(s.held_out for s in scenarios),
        "set": set_summary(scenarios),
        "systems": {name: score.summary(done) for name, done in results.items()},
        "usage": asdict(usage),
        "load": loads,  # of the Mac in the minute before each scenario
    }
    if judge_model:
        totals, details = asyncio.run(compare(judge_model, results, judge_usage))
        for name, total in totals.items():
            report["systems"][name]["wording"] = total
            wanted = report["set"]["moments"]
            unjudged = any("problem" in entry for entry in details)
            total["solved_share"] = (
                round(total["solved"] / wanted, 3) if wanted and not unjudged else None
            )
        report["judge_usage"] = asdict(judge_usage)
        report["judgements"] = details
    report["missed_limits"] = {
        name: missed
        for name, totals in report["systems"].items()
        if SYSTEMS[name].has_limits and (missed := score.missed_limits(totals))
    }
    report["scenarios"] = {
        name: {r.scenario.name: [asdict(j) for j in r.judged] for r in done}
        for name, done in results.items()
    }
    return report


def note_held_out_run(report: dict[str, Any], path: Path = HELD_OUT_RUNS) -> None:
    """Every look at the held-out set is written down, because each one makes it weaker."""
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {key: report[key] for key in ("created_at", "model", "voice", "systems")}
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(line, ensure_ascii=False) + "\n")
