"""The state of a session, as the status display shows it."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Status:
    """What the session is doing, for the status display."""

    state: str  # starting, live, reconnecting, interrupted, stopped or error
    endpoint: str | None = None  # the engine endpoint in use, or the one that was lost
    fallback: bool = False  # live on an endpoint other than the preferred one
    detail: str | None = None  # the reason of an error

    def describe(self) -> str:
        if self.state == "live":
            return f"live on {self.endpoint}" + (" (fallback)" if self.fallback else "")
        if self.state == "reconnecting":
            return f"reconnecting: engine {self.endpoint} lost"
        if self.state == "interrupted":
            return "captions interrupted: no engine available, retrying"
        if self.state == "error":
            return f"stopped by an error: {self.detail}"
        return self.state
