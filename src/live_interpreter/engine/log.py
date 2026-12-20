"""Structured engine logs: one JSON object per line on standard error.

Logs carry identifiers, timings and counts, never session text, unless the debug option
`debug.log_text` is on.
"""

import json
import sys
import time
from typing import Any

from live_interpreter.config import redact_data

_text = False  # debug.log_text


def log(event: str, **fields: Any) -> None:
    record = {"ts": round(time.time(), 3), "event": event, **fields}
    print(json.dumps(redact_data(record)), file=sys.stderr, flush=True)


def log_text_on() -> None:
    global _text
    _text = True
    print("li engine: warning: debug.log_text is on; session text is logged", file=sys.stderr)


def log_text(event: str, **fields: Any) -> None:
    """Session text, logged only with the debug option on."""
    if _text:
        log(event, **fields)
