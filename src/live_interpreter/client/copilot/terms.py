"""Names and terms of the notes that speech recognition misspells. Pure.

Only two things are replaced: what the user has listed as a mishearing, and words that sound the
same as a long term. Short terms sound like ordinary words too often ("Kafka", "cough car"); the
model sees the list and understands most of them, and the user can list the rest.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from functools import lru_cache

MIN_SOUNDS = 5  # consonants; with fewer, ordinary words sound the same
SURE_SOUNDS = 8  # "post grass sequel" and PostgreSQL differ in all but their consonants
MAX_WORDS = 4  # "post grass sequel" is PostgreSQL
_SECTION = re.compile(r"^#+ [^\n]*\bterms\b[^\n]*\n(.*?)(?=^#+ |\Z)", re.I | re.M | re.S)
_ENTRY = re.compile(r"([^,;:()\n]+)(?:\(([^)\n]*)\))?(?::[^\n]*)?")
_MIXED = re.compile(r"\b[A-Za-z]*[a-z][A-Z][A-Za-z]*\b")  # PostgreSQL, GitHub
_VOWELS = re.compile(r"[aeiouy]+", re.IGNORECASE)
_WORD = re.compile(r"[\w']+")

# Letters that sound alike to a recogniser get the same sign; vowels, h, w and y get none
_SOUNDS = [
    (re.compile(pattern), sign)
    for pattern, sign in (
        (r"ph", "f"),
        (r"[sc]h|tch|j|g(?=[eiy])", "J"),
        (r"th|[dt]", "T"),
        (r"x", "KS"),
        (r"c(?=[eiy])|[sz]", "S"),
        (r"ck|[ckqg]", "K"),
        (r"[bp]", "P"),
        (r"[fv]", "F"),
        (r"[a-z']", lambda m: m[0].upper() if m[0] in "lmnr" else ""),
    )
]
_SPELLED = {"C": "S", "G": "J", "J": "J", "W": "TPL", "X": "KS", "F": "F", "S": "S", "Z": "S"}


@lru_cache(maxsize=20_000)
def _sounds(word: str) -> str:
    if word.isupper() and len(word) <= 3 and "Q" not in word:  # said letter by letter
        return "".join(_SPELLED.get(c) or _sounds(c.lower()) for c in word)
    text = re.sub(r"\d", "", word.lower())
    for pattern, sign in _SOUNDS:
        text = pattern.sub(sign, text)
    return text


def _key(words: list[str]) -> str:
    """The consonants. "It breaks" has those of Databricks, so a short key also holds whether a
    vowel begins and how many vowels there are."""
    key = re.sub(r"(.)\1+", r"\1", "".join(map(_sounds, words)))
    if len(key) >= SURE_SOUNDS:
        return key
    vowels = len(_VOWELS.findall(" ".join(words)))
    return f"{key}{vowels}{'v' if words and _VOWELS.match(words[0]) else ''}"


def _long(key: str) -> bool:
    return sum(sign.isupper() for sign in key) >= MIN_SOUNDS


def _alike(said: str, term: str, key: str) -> bool:
    """Also spelled alike: "promotes" has the sounds of Prometheus. The fewer sounds, the more."""
    said, term = (re.sub(r"\W", "", text.lower()) for text in (said, term))
    needed = 0.8 if sum(map(str.isupper, key)) == MIN_SOUNDS else 0.55
    return SequenceMatcher(None, said, term).ratio() >= needed


@dataclass(frozen=True)
class Terms:
    listed: tuple[tuple[re.Pattern[str], str], ...] = ()  # mishearings of the user
    by_sound: tuple[tuple[str, str], ...] = ()

    @classmethod
    def of(cls, notes: str) -> Terms:
        """Of a section "Terms": "Kafka (cough car, calf car), Argo CD". Words such as PostgreSQL
        are terms wherever they stand."""
        listed: list[tuple[re.Pattern[str], str]] = []
        terms: dict[str, None] = {}
        for section in _SECTION.findall(notes):
            for entry in _ENTRY.finditer(section):
                if not (term := entry[1].strip(" -*.\t")):
                    continue
                terms[term] = None
                for heard in (entry[2] or "").split(","):
                    if len(heard := heard.strip()) > 1:
                        spaced = r"\s+".join(map(re.escape, heard.split()))
                        listed.append((re.compile(rf"\b{spaced}\b", re.I), term))
        terms |= dict.fromkeys(_MIXED.findall(notes))
        keys = [(_key(_WORD.findall(term)), term) for term in terms]
        return cls(tuple(listed), tuple(k for k in keys if _long(k[0])))

    def correct(self, text: str) -> str:
        for pattern, term in self.listed:
            text = pattern.sub(lambda _, term=term: term, text)
        for key, term in self.by_sound:
            text = self._replaced(text, key, term)
        return text

    @staticmethod
    def _replaced(text: str, key: str, term: str) -> str:
        found = list(_WORD.finditer(text))
        i = len(found) - 1
        while i >= 0:  # from the end, so that the earlier positions stay right
            for count in range(1, min(MAX_WORDS, i + 1) + 1):
                span = found[i - count + 1 : i + 1]
                whole = text[span[0].start() : span[-1].end()]
                if re.search(r"[^\w' -]", whole):
                    break  # not across the end of a sentence
                if _key([m[0] for m in span]) == key and _alike(whole, term, key):
                    text = text[: span[0].start()] + term + text[span[-1].end() :]
                    i -= count - 1
                    break
            i -= 1
        return text
