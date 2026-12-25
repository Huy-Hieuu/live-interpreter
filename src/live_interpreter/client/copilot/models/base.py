"""The interface every text model implements."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

type OnText = Callable[[str], None]
"""Receives the next characters of an answer that is still being written."""


class ModelError(Exception):
    """The model gave no answer; the message says why and never contains call text."""


class SetupError(ModelError):
    """The configuration of the model cannot work; the message names the setting."""


@dataclass(frozen=True)
class ModelRequest:
    system: str
    """Instructions and notes: the part that stays the same during a session."""
    prompt: str
    max_tokens: int = 300
    timeout_s: float = 5.0


class TextModel(Protocol):
    recipient: str | None
    """Who receives the text; None when it stays on this Mac."""

    async def warm_up(self, system: str) -> None:
        """Do what is slow only once, so the first request does not wait for it."""
        ...

    async def ask(self, request: ModelRequest, on_text: OnText | None = None) -> str:
        """The whole answer. Cancelling the call cancels the request at the model."""
        ...

    async def aclose(self) -> None: ...
