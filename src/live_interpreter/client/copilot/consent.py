"""The user's agreement that call text goes to a recipient outside this Mac.

It is kept per recipient in the data directory, so another provider asks again.
"""

from __future__ import annotations

import json
from pathlib import Path

FILE = "copilot-agreements.json"


def notice(recipient: str | None) -> str:
    """What the user reads before the copilot runs."""
    if recipient is None:
        return "The copilot uses a model on this Mac. The text of your calls stays here."
    return (
        f"The copilot sends the text of your calls and the notes you choose to {recipient}. "
        "Audio is never sent. The other people in the call are not told."
    )


def _load(data_dir: Path) -> list[str]:
    try:
        found = json.loads((data_dir / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []  # an unreadable file means asking again
    return [name for name in found if isinstance(name, str)] if isinstance(found, list) else []


def agreed(data_dir: Path, recipient: str) -> bool:
    return recipient in _load(data_dir)


def agree(data_dir: Path, recipient: str) -> None:
    names = sorted({*_load(data_dir), recipient})
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / FILE).write_text(json.dumps(names) + "\n", encoding="utf-8")
