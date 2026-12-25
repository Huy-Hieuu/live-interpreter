"""Figures in English text as values, so "two weeks" and "2 weeks" name the same number."""

from __future__ import annotations

import re

_UNITS = (
    ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
    + ("ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen")
    + ("eighteen", "nineteen")
)
_TENS = ("twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")
_VALUES = {word: value for value, word in enumerate(_UNITS)} | {
    word: value * 10 for value, word in enumerate(_TENS, start=2)
}
_SCALES = {"hundred": 100, "thousand": 1000, "million": 1_000_000, "billion": 1_000_000_000}
# "ninth" of a date; "first", "second" and "third" usually name no figure
_VALUES |= {
    word: value
    for value, word in enumerate(
        ("fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth", "eleventh", "twelfth"),
        4,
    )
} | {f"{word}th": value for value, word in enumerate(_UNITS) if value > 12}
_VALUES |= {"twentieth": 20, "thirtieth": 30}
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
) + ("october", "november", "december")
DATES = {*_DAYS, *_MONTHS} - {"may"}  # nearly always the verb
# "Three things: ..." announces a list and is no claim
_LIST = re.compile(
    r"\b\w+ (?:other |more )?(?:thing|point|question|answer|part|option|step)s\b", re.IGNORECASE
)
_TOKEN = re.compile(r"\d{1,2}:\d{2}|\d[\d,]*(?:\.\d+)?(?:[kK]\b)?|[A-Za-z]+")


def _number(token: str) -> float:
    scale = 1000 if token[-1] in "kK" else 1
    return float(token.rstrip("kK").replace(",", "")) * scale


def _text(value: float) -> str:
    return f"{value:g}" if value < 1e6 else f"{value:.0f}"


def plain_numbers(vietnamese: str) -> str:
    """Vietnamese writes 1.800 for 1,800 and 1,5 for 1.5; the numbers as English writes them."""
    text = re.sub(
        r"(?<![\d.,])\d{1,3}(?:\.\d{3})+(?![\d.]*\d)", lambda m: m[0].replace(".", ""), vietnamese
    )
    return re.sub(r"(?<![\d.,])(\d+),(\d{1,2})(?!\d)", r"\1.\2", text)


def unknown_in_meaning(vietnamese: str, *known: str) -> set[str]:
    """`unknown_figures` for the meaning, which writes March as "tháng 3", Friday as "thứ 6",
    2:00 as "2 giờ" and "one week" as "1 tuần"."""
    times = {time for source in known for time in figures(source) if ":" in time}

    def name(names: tuple[str, ...], first: int, match: re.Match[str]) -> str:
        at = int(match[1]) - first
        return f" {names[at]} " if 0 <= at < len(names) else match[0]

    def clock(match: re.Match[str]) -> str:
        hour, minutes = int(match[1]), match[2] or "00"
        same = {f"{h}:{minutes}" for h in (hour, hour - 12)} | {f"{hour:02}:{minutes}"}
        return " " if same & times else match[0]

    text = re.sub(r"\btháng (\d{1,2})\b", lambda m: name(_MONTHS, 1, m), plain_numbers(vietnamese))
    text = re.sub(r"\bthứ (\d)\b", lambda m: name(_DAYS, 2, m), text)
    text = re.sub(r"\b(\d{1,2})(?: ?giờ|h)(?: ?(\d{2})\b)?", clock, text)
    return unknown_figures(text, *known) - {"1"}


def figures(text: str) -> set[str]:
    """Numbers (by value), clock times, weekdays and months. The words "one" and "zero" alone
    are left out, because they are rarely counts ("this one", "never zero"), and so are counts
    of things to say."""
    found: set[str] = set()
    total = current = 0.0
    words = 0  # number words read so far
    only_one = False

    def flush() -> None:
        nonlocal total, current, words
        if words and not (words == 1 and only_one):
            found.add(_text(total + current))
        total = current = 0.0
        words = 0

    text = re.sub(r"\ba (?=(?:hundred|thousand|million|billion)\b)", "1 ", text, flags=re.I)
    for match in _TOKEN.finditer(_LIST.sub(" ", text)):
        token = match.group().lower()
        if token[0].isdigit():
            flush()
            if ":" in token:
                found.add(token)
                continue
            current, words, only_one = _number(token), 1, False
            continue  # a scale word may follow: "48 thousand"
        if token in _VALUES:
            value = _VALUES[token]
            # "twenty one" is one number, "three four" are two
            if words and not (current % 100 == 0 or (current % 10 == 0 and 0 < value < 10)):
                flush()
            only_one = token in ("zero", "one") and not words
            current += value
            words += 1
        elif token in _SCALES and words:
            if token == "hundred":
                current *= 100
            else:
                total += current * _SCALES[token]
                current = 0.0
            words += 1
        elif token == "and" and words and (total or current >= 100):
            continue
        else:
            flush()
            if token.removesuffix("s") in DATES:
                found.add(token.removesuffix("s"))
    flush()
    return found


def unknown_figures(text: str, *known: str) -> set[str]:
    """Figures of `text` that occur in none of the known texts."""
    return figures(text) - set().union(*(figures(source) for source in known))
