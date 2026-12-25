"""The interface every text model implements."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

type OnText = Callable[[str], None]
"""Receives the next characters of an answer that is still being written."""


class ModelError(Exception):
    """The model gave no answer; the message says why and never contains call text."""


@dataclass(frozen=True)
class ModelRequest:
    system: str
    """Instructions and notes: the part that stays the same during a session."""
    prompt: str


class TextModel(Protocol):
    recipient: str | None
    """Who receives the text; None when it stays on this Mac."""

    async def ask(self, request: ModelRequest, on_text: OnText | None = None) -> str:
        """The whole answer. Cancelling the call cancels the request at the model."""
        ...

    async def aclose(self) -> None: ...
