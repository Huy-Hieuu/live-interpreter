"""What may appear on the screen. A pure check of every suggestion, because no instruction to a
model can rule out an invented fact."""

from __future__ import annotations

import re
from itertools import pairwise

from .figures import DATES, figures, unknown_figures
from .notes import Notes
from .turns import common, words

MAX_WORDS = 30
MAX_SENTENCES = 2
_MARKS = re.compile(r"[\[\]{}<>*#_|`]|https?:|www\.|^\s*(?:[-•]|\d+[.)])\s", re.MULTILINE)
_REMARK = re.compile(
    r"\b(?:replace (?:this|the|with)|fill in|insert|you (?:could|can|should|might) (?:say|answer)"
    r"|he (?:could|can|should) say|note:|as an ai|your notes|(?:not|nothing) in (?:my|the) notes"
    r"|private)\b|^(?:say|option)\b",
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
# Claims a model likes to add, although nobody asked: each needs the words themselves in the
# notes or in the call. Found in the scoring runs, where a second request to a model that
# compares the answer with the notes recognised none of them.
_CLAIM = re.compile(
    # limits and absolutes
    r"\b(?P<limit>lower|lowest|minimum|maximum|certified|nobody|always|never)\b"
    # to refuse a guarantee is no claim: "I can't guarantee that date"
    r"|(?<!can't )(?<!cannot )(?<!not )(?<!no )\b(?P<promise>guarantee\w*)\b"
    r"|\b(?P<only>only (?:our|my|we|i))\b"
    # what he knows or has already done
    r"|\bi(?:'m| am| have|'ve|) (?:\w+ )?(?P<done>learn(?:ing)?|familiar|comfortable|expert|checked"
    r"|tested|asked|talked|spoken|discussed|confirmed|sent)\b"
    # what he gives away; "I can't do it for free" is no such offer
    r"|\b(?:i|we) (?:can|could|will) (?:\w+ ){0,5}?(?P<offer>(?:better|lower) (?:rate|price)"
    r"|discount|cheaper|for free|free of charge|(?:no|without) extra cost)\b"
    # who pays: a small model turns "every two weeks, 14 days to pay" around
    r"|\b(?P<pays>(?:i|we) (?:pay|need (?:[\w-]+ ){1,2}days to pay))\b"
    # when he will do something, and how fast
    r"|\b(?P<when>quickly|soon|shortly|today|tomorrow|tonight|right away"
    r"|(?:this|next) (?:morning|afternoon|evening|week|month)|after lunch"
    r"|after (?:the|this) (?:call|meeting)|by the end of"
    r"|in an? (?:few )?(?:minute|hour|day|week)s?)\b",
    re.IGNORECASE,
)
# an amount with its currency: "$300", "three hundred dollars", "10 percent"
_MONEY = re.compile(
    r"[$€£] ?[\d,.]*\d|(?:[\w,.-]+ ){0,3}[\w,.-]+ ?(?:dollars?|euros?|pounds?|usd|eur|percent|%)",
    re.IGNORECASE,
)
_AGREES = re.compile(
    r"\b(?:i|we)(?:'ll|'m| can| could| will| would| am| are)? (?:\w+ )?(?:do|accept|take|agree|go"
    r"|offer|work|make|give|start|lower|okay|ok|fine|happy)\b"
    r"|^(?:yes|yeah|sure|okay|ok|deal|agreed|fine)\b|\b(?:works|is (?:fine|okay|ok|good))\b",
    re.IGNORECASE,
)
_REFUSES = re.compile(r"\b(?:no|not|never|cannot)\b|n't\b", re.IGNORECASE)
# "I'll come back to you" is true. What he brings with him then is a promise.
_BRINGS = re.compile(r"\b(come back to you) with [^.,?!]+", re.IGNORECASE)
# This many words in a row from the private notes are a quotation; shorter runs are often just
# English, such as "the price for the first version". Figures never pass anyway.
PRIVATE_RUN = 6


def _names(text: str) -> set[str]:
    return {name.lower().replace("’", "'").removesuffix("'s") for name in _CAPITAL.findall(text)}


def unknown_names(text: str, *known: str) -> set[str]:
    """Capitalised words inside the sentences of `text` that occur in none of the known texts.
    Days and months are no names; `unknown_figures` knows their forms."""
    found = {word.removesuffix("'s") for word in words(" ".join(known))}
    return _names(text) - found - _COMMON - DATES


def accepts_a_price(say: str, *his: str) -> bool:
    """Whether the words agree to an amount of money that his notes and his own words do not
    contain, so that only the other side has named it. Only he can decide that."""
    return any(
        _AGREES.search(sentence)
        and not (_REFUSES.search(sentence) or "?" in sentence)
        and unknown_figures(" ; ".join(_MONEY.findall(sentence)), *his)
        for sentence in _parts(say)
    )


def _runs(text: str) -> set[tuple[str, ...]]:
    found = words(text)
    return {tuple(found[i : i + PRIVATE_RUN]) for i in range(len(found) - PRIVATE_RUN + 1)}


def trimmed(say: str) -> str:
    """The first sentences that fit. The first one answers, so what is lost matters less."""
    ends = [match.end() for match in _SENTENCE.finditer(say.strip() + " ")]
    fits = [end for end in ends[:MAX_SENTENCES] if len(say[:end].split()) <= MAX_WORDS]
    return say[: fits[-1]].strip() if fits else say.strip()


_CLAUSE = re.compile(r",? (?:and|but|so) |, ")
_DEPENDENT = re.compile(
    r"(?:once|if|when|after|before|as|since|because|while|until)\b", re.IGNORECASE
)


def _parts(text: str) -> list[str]:
    text = text.strip()
    ends = [0, *(match.end() for match in _SENTENCE.finditer(text)), len(text)]
    return [part for a, b in pairwise(ends) if (part := text[a:b].strip())]


def meaning_of(kept: str, say: str, vi: str) -> str:
    """The part of the meaning that belongs to `kept`, the first sentences of `say`; empty when
    that cannot be told."""
    count, parts = len(_parts(kept)), _parts(vi)
    if count == len(_parts(say)):
        return vi
    return " ".join(parts[:count]) if len(parts) == len(_parts(say)) else ""


def _unsourced(sentence: str, notes: str, call: str) -> bool:
    for match in _CLAIM.finditer(sentence):
        assert match.lastgroup
        # A day may come from the other side; what he can, did or guarantees only from his notes
        known = f"{notes} {call}" if match.lastgroup == "when" else notes
        claim = " ".join(words(match[match.lastgroup]))
        if f" {claim} " not in f" {' '.join(words(known))} ":
            return True
    return False


def _kept(sentence: str, notes: str, call: str) -> str:
    """The sentence, or its first clauses, up to a claim that nobody has said."""
    if not _unsourced(sentence, notes, call):
        return sentence
    for match in reversed(list(_CLAUSE.finditer(sentence))):
        head = sentence[: match.start()]
        if not _DEPENDENT.match(head) and not _unsourced(head, notes, call):
            return head + "."
    return ""


def sourced(say: str, vi: str | None, notes: str, call: str) -> tuple[str, str | None]:
    """The words without what claims something nobody has said, and their meaning. The meaning
    is left out when it cannot be told which part of it still belongs to the words."""
    say = _BRINGS.sub(r"\1", say)
    parts = _parts(say)
    kept = [_kept(part, notes, call) for part in parts]
    if kept == parts:
        return say, vi
    left = " ".join(part for part in kept if part)
    meaning = _parts(vi or "")
    if len(meaning) != len(parts) or any(
        k and k != part for k, part in zip(kept, parts, strict=True)
    ):
        return left, None
    return left, " ".join(part for part, k in zip(meaning, kept, strict=True) if k)


def adds_nothing(new: str, shown: str, same_question: bool = True) -> bool:
    """`new` need not replace the answer that is shown: both or neither refuse, and it has only
    words of the other one, or the same figures. When more was said after the question, that
    may have been another question, so then most words must be the same too."""
    if bool(_REFUSES.search(new)) != bool(_REFUSES.search(shown)):
        return False
    said = words(new)
    alike = common(said, words(shown)) / max(len(said), 1)
    return alike >= 0.9 or (figures(new) == figures(shown) and (same_question or alike >= 0.6))


def problem(say: str, notes: Notes, call: str, his_own: bool = False, his: str = "") -> str | None:
    """Why this text must not be shown, or None. The reason contains no text of the call.
    With `his_own`, it is a translation of what he typed: the facts are his. `his` is what he
    said in the call."""
    count = len(say.split())
    if not count:
        return "empty"
    if his_own:
        return "marks or placeholders" if _MARKS.search(say) else None
    if count > MAX_WORDS or len(_SENTENCE.findall(say.strip() + " ")) > MAX_SENTENCES:
        return "too long"
    if _MARKS.search(say):
        return "marks or placeholders"
    if _REMARK.search(say) or _PRAISE.search(say):
        return "a remark instead of words to say"
    # Private figures are in neither text, so they count as unknown and never pass
    if unknown_figures(say, notes.public, call):
        return "a figure without a source"
    if unknown_names(say, notes.public, call):
        return "a name without a source"
    if accepts_a_price(say, notes.public, his):
        return "a price that only they named"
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
