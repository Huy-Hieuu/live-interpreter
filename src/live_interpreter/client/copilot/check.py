"""What may appear on the screen. A pure check of every suggestion, because no instruction to a
model can rule out an invented fact."""

from __future__ import annotations

import re

from .figures import unknown_figures
from .notes import Notes
from .turns import words

MAX_WORDS = 30
MAX_SENTENCES = 2
_MARKS = re.compile(r"[\[\]{}<>*#_|`]|https?:|www\.|^\s*(?:[-•]|\d+[.)])\s", re.MULTILINE)
_REMARK = re.compile(
    r"\b(?:replace (?:this|the|with)|fill in|insert|you (?:could|can|should|might) (?:say|answer)"
    r"|he (?:could|can|should) say|note:|as an ai|your notes|my notes|private)\b|^(?:say|option)\b",
    re.IGNORECASE,
)
_PRAISE = re.compile(
    r"^(?:that(?:'s| is) an? )?(?:great|good|excellent|interesting|fantastic) (?:question|point)",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"[.!?]+(?:\s+|$)")
_CAPITAL = re.compile(r"(?<![.!?]\s)(?<!^)\b[A-Z][\w'’]*")
# Capitals that are no claim about a person, company or product
_COMMON = {
    *("i", "i'm", "i'll", "i've", "i'd", "english", "vietnamese", "ok", "mr", "ms", "dr"),
    *("api", "pdf", "csv", "ui", "url", "html", "sql", "id", "it", "pc", "tv", "usd", "am", "pm"),
}
# This many words in a row from the private notes are a quotation; shorter runs are often just
# English, such as "the price for the first version". Figures never pass anyway.
PRIVATE_RUN = 6


def _names(text: str) -> set[str]:
    return {name.lower().replace("’", "'").removesuffix("'s") for name in _CAPITAL.findall(text)}


def _runs(text: str) -> set[tuple[str, ...]]:
    found = words(text)
    return {tuple(found[i : i + PRIVATE_RUN]) for i in range(len(found) - PRIVATE_RUN + 1)}


def trimmed(say: str) -> str:
    """The first sentences that fit. The first one answers, so what is lost matters less."""
    ends = [match.end() for match in _SENTENCE.finditer(say.strip() + " ")]
    fits = [end for end in ends[:MAX_SENTENCES] if len(say[:end].split()) <= MAX_WORDS]
    return say[: fits[-1]].strip() if fits else say.strip()


def problem(say: str, notes: Notes, call: str) -> str | None:
    """Why this text must not be shown, or None. The reason contains no text of the call."""
    count = len(say.split())
    if not count:
        return "empty"
    if count > MAX_WORDS or len(_SENTENCE.findall(say.strip() + " ")) > MAX_SENTENCES:
        return "too long"
    if _MARKS.search(say):
        return "marks or placeholders"
    if _REMARK.search(say) or _PRAISE.search(say):
        return "a remark instead of words to say"
    # Private figures are in neither text, so they count as unknown and never pass
    if unknown_figures(say, notes.public, call):
        return "a figure without a source"
    known = {word.removesuffix("'s") for word in words(f"{notes.public} {call}")}
    if _names(say) - known - _COMMON:
        return "a name without a source"
    if _runs(say) & (_runs(notes.private) - _runs(notes.public) - _runs(call)):
        return "private notes"
    return None


# Shown instead of a rejected answer: true in every call, and it wins time.
SAFE = {
    "question": (
        "Let me check that, and I'll come back to you.",
        "Để tôi kiểm tra rồi báo lại.",
    ),
    "risk": (
        "I can't promise that right now. Let me check it and come back to you.",
        "Tôi chưa thể hứa ngay. Để tôi xem lại rồi trả lời.",
    ),
}
