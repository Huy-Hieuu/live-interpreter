"""Parakeet subword tokens become timed words; no model runs."""

from dataclasses import dataclass

from live_interpreter.engine.adapters.asr_parakeet_mlx import words_of
from live_interpreter.engine.ports import Word


@dataclass
class Token:
    text: str
    start: float
    end: float


def test_tokens_join_into_words_with_the_span_of_their_pieces() -> None:
    tokens = [
        Token("The", 0.08, 0.16),
        Token(" Kub", 0.24, 0.4),
        Token("ern", 0.4, 0.48),
        Token("etes", 0.48, 0.64),
        Token(" mig", 0.72, 0.88),
        Token("ration", 0.88, 1.12),
        Token(".", 1.12, 1.2),
    ]
    assert words_of(tokens) == [  # type: ignore[arg-type]
        Word("The", 80, 160),
        Word("Kubernetes", 240, 640),
        Word("migration.", 720, 1200),
    ]


def test_no_tokens_no_words() -> None:
    assert words_of([]) == []
    assert words_of([Token(" ", 0.0, 0.08)]) == []  # type: ignore[list-item]
