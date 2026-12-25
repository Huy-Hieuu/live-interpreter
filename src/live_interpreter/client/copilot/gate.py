"""Which words of the other side are worth asking the model about. Pure.

The gate only removes clear cases. It costs nothing, so most of a call never leaves the Mac as
a request of its own; whether help is really needed is decided by the model.
"""

from __future__ import annotations

import re

from .figures import figures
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


def worth_asking(text: str) -> bool:
    """The turn has ended: may it need an answer from the user?"""
    if substance(_CHECK.sub(" ", text)) < 2:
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
