"""`li copilot check`: shows who receives the text of a call, asks for agreement, and times one
invented question."""

from __future__ import annotations

import asyncio
import sys

from live_interpreter.config import Config

from . import consent, notes, prompt
from .models import AgreementNeeded, Gateway, ModelRequest, open_gateway

QUESTION = ModelRequest(
    "You help a person in a meeting. Answer in one short sentence.",
    "They ask: Could you send the notes after this call? The answer is yes.",
    timeout_s=30.0,
)


def _open(config: Config, model: str | None, agree: bool) -> Gateway:
    try:
        gateway = open_gateway(config, model)
        print(consent.notice(gateway.recipient))
        return gateway
    except AgreementNeeded as needed:
        print(consent.notice(needed.recipient))
        if not agree:
            if not sys.stdin.isatty():
                raise
            if input("Do you agree? [y/N] ").strip().lower() not in ("y", "yes"):
                raise
        consent.agree(config.data_dir, needed.recipient)
        return open_gateway(config, model)


def run(config: Config, model: str | None, agree: bool) -> int:
    """Raises ModelError when the model cannot be used, NotesError when the notes cannot."""
    chosen = notes.load(config.data_dir, config.copilot.notes)
    gateway = _open(config, model, agree)

    async def ask() -> str:
        try:
            if config.copilot.notes:
                await gateway.warm_up(prompt.system(chosen))
            await gateway.warm_up(QUESTION.system)
            await gateway.ask(QUESTION, by_user=True)  # the first one may be slower
            return await gateway.ask(QUESTION, by_user=True)
        finally:
            await gateway.aclose()

    answer = asyncio.run(ask())
    times = gateway.report()
    first, complete = times["first_word_ms"], times["complete_ms"]
    print(f"Answer: {answer}")
    if first and complete:
        print(f"First word after {first['p50']} ms, complete after {complete['p50']} ms.")
    return 0
