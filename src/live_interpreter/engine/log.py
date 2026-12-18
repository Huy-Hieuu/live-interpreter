"""Structured engine logs: one JSON object per line on standard error.

Logs carry identifiers, timings and counts, never session text.
"""

import json
import sys
import time
from typing import Any


def log(event: str, **fields: Any) -> None:
    record = {"ts": round(time.time(), 3), "event": event, **fields}
    print(json.dumps(record), file=sys.stderr, flush=True)
