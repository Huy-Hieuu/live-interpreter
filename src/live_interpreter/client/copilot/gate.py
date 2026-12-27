"""Which words of the other side are worth asking the model about. Pure.

The gate only removes clear cases. It costs nothing, so most of a call never leaves the Mac as
a request of its own; whether help is really needed is decided by the model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from .figures import figures
from .turns import after as text_after
from .turns import substance, words

_CHECK = re.compile(
    r"\b(?:can|do) you (?:hear|see) (?:me|us|my screen|it)\b|\bare you (?:there|still there)\b"
    r"|\bhow are you\b|\bhow('s| is) it going\??$|\bis my (?:mic|sound)\b",
    re.IGNORECASE,
)
_QUESTION = re.compile(
    r"\?|(?:^|[.!,]\s+|\b(?:and|so|but)\s+)(?:what|when|where|who|which|why|how|can|could|would"
    r"|will|do|does|did|is|are|have|has|should|may)\s+(?:you|we|i|it|the|your|that|this|there"
    r"|much|many|long|soon|about)\b",
    re.IGNORECASE,
)
_YOU = re.compile(r"\b(?:you|your|you're|you'll|you've|you'd)\b(?! know\b)", re.IGNORECASE)
_RISK = re.compile(
    r"\b(?:free|pay|paid|payment|price|cost|costs|budget|discount|cheap|cheaper|rate|invoice"
    r"|refund|penalty|deadline|guarantee|promise|contract|sign|legal|liab\w+|agreed|agreement"
    r"|included?|extra|scope|deliver\w*|by (?:monday|tuesday|wednesday|thursday|friday|tomorrow"
    r"|tonight)|this week|next week|weekend|overtime|on call|exclusive)\b",
    re.IGNORECASE,
)


def asks(text: str) -> bool:
    """A question or a risky subject: worth preparing for while the sentence is still spoken."""
    return bool(_QUESTION.search(text) or (_RISK.search(text) and _YOU.search(text)))


_AUX = r"(?:can|could|would|will|do|does|did|is|are|have|has|should|may)"
_OPENS_QUESTION = re.compile(
    r"\s*(?:(?:and|so|but|okay|ok|well|then|also|nice|great|good|cool|perfect|sure|right|alright"
    r"|yeah|yes|no|hmm|oh|i see|got it|thanks|thank you)\b[,\s]*)*"
    rf"(?:(?:who|what|why|how|where)\b|(?:when|which)\s+{_AUX}\b"
    rf"|{_AUX}\s+(?:you|we|i|it|they|the|your|that|this|there)\b)",
    re.IGNORECASE,
)


# A statement does not end with "that" or "for", a question does: "What would you charge for that".
_QUESTION_GOES_ON = re.compile(
    r"\b(?:and|or|but|so|because|if|when|the|a|an|of|is|are|was|i|we|my|your|our|um|uh|hmm"
    r"|you|they|would|could|can|will|does|did|should|has)$",
    re.IGNORECASE,
)
_CHANGES = re.compile(
    r"\b(?:not|no|never|without|instead|or|but|than|except|only)\b|n't\b", re.IGNORECASE
)


_REASON = re.compile(
    r"\W*(?:because|since|so (?:that )?(?:we|i|they|he|she|my|our))\b[^.!?]*[.!?]*\s*$",
    re.IGNORECASE,
)


def _last_sentence(text: str) -> str:
    return re.split(r"[.!?]\s+", text.strip())[-1]


def half_question(text: str) -> bool:
    """The last sentence begins as a question, and its words do not yet say which one: an answer
    to them could never be shown."""
    sentence = _last_sentence(text)
    return bool(
        sentence[-1:].isalnum() and _OPENS_QUESTION.match(sentence) and not whole_question(text)
    )


def whole_question(text: str) -> bool:
    """The last sentence has the words of a question; only its mark may still be missing."""
    sentence = _last_sentence(text)
    return bool(
        sentence[-1:].isalnum()
        and len(words(sentence)) >= 4
        and _OPENS_QUESTION.match(sentence)
        and not _QUESTION_GOES_ON.search(sentence)
    )


def has_content(text: str) -> bool:
    """More than fillers and "can you hear me"."""
    return substance(_CHECK.sub(" ", text)) >= 2


def worth_asking(text: str) -> bool:
    """The turn has ended: may it need an answer from the user?"""
    if not has_content(text):
        return False
    return bool(asks(text) or _YOU.search(text) or _RISK.search(text) or figures(text))


_CLOSING = re.compile(
    r"(?:\s|,|\.|\b(?:right|you know|thanks|thank you|please|okay|ok|yeah|or something|then)\b)*",
    re.IGNORECASE,
)


def same(prepared: str, complete: str) -> bool:
    """True when an answer prepared for `prepared` also answers `complete`."""
    before, after = words(prepared), words(complete)
    if before != after[: len(before)]:
        return False
    return _CLOSING.fullmatch(" ".join(after[len(before) :])) is not None


def gives_reason(question: str, complete: str) -> bool:
    """After the words of `question` came only why they ask it, so the question has ended."""
    return _REASON.match(text_after(complete, len(words(question)))) is not None


def covers(prepared: str, complete: str) -> bool:
    """True when an answer to `prepared`, the words of a question so far, can be shown for
    `complete`: only a few words or its reason came after it, and nothing that can turn the
    answer around."""
    before, after = words(prepared), words(complete)
    if before != after[: len(before)]:
        return False
    marked = prepared.rstrip().endswith("?")
    if not marked and not whole_question(prepared):
        return False
    rest = " ".join(after[len(before) :])
    few = len(after) - len(before) <= 4 or gives_reason(prepared, complete)
    return few and not (
        _RISK.search(rest)
        or _CHANGES.search(rest)
        or figures(rest)
        or (marked and _OPENS_QUESTION.match(rest))
    )


# In the notes: "Me: Hieu (Hugh, Hew), developer" with ways his name is misheard, and
# "Others: Marta (lead), Jonas" for people who also talk with each other.
_ME = re.compile(r"^\W*me:\s*([^,.;(\n]+)(?:\(([^)\n]*)\))?", re.IGNORECASE | re.MULTILINE)
_OTHERS = re.compile(r"\bothers:\s*([^.\n]+)", re.IGNORECASE)
_NAME = re.compile(r"[^\W\d_][\w'-]+")


@dataclass(frozen=True)
class People:
    """Who takes part, as far as the notes say it."""

    me: frozenset[str] = frozenset()
    others: frozenset[str] = frozenset()

    @classmethod
    def of(cls, notes: str) -> People:
        me, others = _ME.search(notes), _OTHERS.search(notes)
        if not me or not others:
            return cls()
        mine = _NAME.findall(f"{me[1]} {me[2] or ''}".lower())
        listed = re.split(r",|\band\b", re.sub(r"\([^)]*\)", "", others[1]))
        theirs = [name[0].lower() for part in listed if (name := _NAME.search(part))]
        return cls(frozenset(mine), frozenset(theirs))

    def may_mean_him(self, text: str, he_takes_part: bool) -> bool:
        """With several others, a turn is for him only when his name is called, or when he has
        just taken part and nobody else is called. Otherwise it is for him."""
        if len(self.others) < 2:
            return True
        said = words(text)
        if any(_sounds_like(word, name) for word in said for name in self.me):
            return True
        return he_takes_part and not self.others.intersection(said)


def _sounds_like(word: str, name: str) -> bool:
    return word == name or SequenceMatcher(None, word, name).ratio() > 0.75
