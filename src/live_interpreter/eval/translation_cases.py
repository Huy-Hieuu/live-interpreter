"""A small check set of invented sentences for the translator: facts must be kept, short
segments stay short, and the second part of a split sentence must not repeat the first."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from live_interpreter.engine.ports import SegmentPair, Translator

REPEAT_SHARE = 0.5  # of the previous translation's word trigrams found again


@dataclass(frozen=True)
class Case:
    name: str
    segments: tuple[str, ...]  # translated in order, each with the earlier ones as context
    keep: tuple[str, ...] = ()  # names (exact) and numbers (digits only) the result must keep
    max_words: int | None = None  # of the last translation
    avoid: tuple[str, ...] = ()  # words that only a word-by-word translation contains


# Invented sentences; names, companies and figures are fictional.
CASES = [
    Case(
        "date, version and names",
        ("Priya Sharma will present the Acme Ledger 3.2 release on 14 March 2025.",),
        keep=("Priya Sharma", "Acme Ledger", "3.2", "14", "2025"),
    ),
    Case(
        "amount and deadline",
        ("The contract is worth $48,500 and must be signed by June 30.",),
        keep=("48,500", "30"),
    ),
    Case(
        "count, percentage and place",
        ("Our team in Berlin closed 1,250 tickets in the third quarter, up 18 percent.",),
        keep=("Berlin", "1,250", "18"),
    ),
    Case(
        "person and time",
        ("Please send the invoice to Daniel Okafor before 5 p.m. on Friday.",),
        keep=("Daniel Okafor",),  # not 5: 17 giờ is a faithful rendering of 5 p.m.
    ),
    Case("acknowledgement", ("Okay.",), max_words=3),
    Case("thanks", ("Thanks, everyone.",), max_words=6),
    Case(
        "idiom with fillers",
        ("Um, well, you know, moving to the new office was a piece of cake.",),
        avoid=("bánh", "um", "bạn biết"),
    ),
    Case(
        "split relative clause",
        (
            "The new dashboard that we showed to the finance team last week",
            "now loads in under 2 seconds.",
        ),
        keep=("2",),
    ),
    Case(
        "split condition",
        (
            "If the migration to Kubernetes finishes by Thursday,",
            "we can switch off the old servers over the weekend.",
        ),
        keep=("Kubernetes",),
    ),
]


def _digits(text: str) -> set[str]:
    """Numbers in a text with separators removed, so 48,500 matches 48.500 and 3.2 matches 3,2."""
    return {re.sub(r"\D", "", n) for n in re.findall(r"\d[\d.,]*\d|\d", text)}


def missing_facts(keep: Sequence[str], translation: str) -> list[str]:
    numbers = _digits(translation)

    def kept(fact: str) -> bool:
        if re.fullmatch(r"[\d.,]+", fact):
            return re.sub(r"\D", "", fact) in numbers
        return fact in translation

    return [fact for fact in keep if not kept(fact)]


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def repeats(previous: str, current: str) -> bool:
    """Whether the current translation repeats a large part of the previous one."""
    words, found = _words(previous), _words(current)
    n = min(3, len(words))
    if n == 0:
        return False
    grams = {tuple(words[i : i + n]) for i in range(len(words) - n + 1)}
    current_grams = {tuple(found[i : i + n]) for i in range(len(found) - n + 1)}
    return len(grams & current_grams) / len(grams) > REPEAT_SHARE


@dataclass(frozen=True)
class CaseResult:
    name: str
    segments: tuple[str, ...]
    outputs: list[str]
    problems: list[str]  # empty when the case passes


async def run_case(translator: Translator, case: Case) -> CaseResult:
    context: list[SegmentPair] = []
    outputs: list[str] = []
    problems: list[str] = []
    for segment in case.segments:
        try:
            text = await translator.translate(segment, context)
        except Exception as exc:  # a failure fails the case; the set goes on
            problems.append(f"translation failed: {type(exc).__name__}")
            break
        outputs.append(text)
        context.append(SegmentPair(segment, text))
    if not problems:
        if lost := missing_facts(case.keep, " ".join(outputs)):
            problems.append(f"lost {', '.join(lost)}")
        if literal := [w for w in case.avoid if re.search(rf"\b{w}\b", outputs[-1], re.I)]:
            problems.append(f"word by word: {', '.join(literal)}")
        if case.max_words and len(outputs[-1].split()) > case.max_words:
            problems.append(f"longer than {case.max_words} words")
        if any(repeats(a, b) for a, b in zip(outputs, outputs[1:], strict=False)):
            problems.append("repeats the previous part")
    return CaseResult(case.name, case.segments, outputs, problems)


async def run_cases(translator: Translator) -> list[CaseResult]:
    return [await run_case(translator, case) for case in CASES]
