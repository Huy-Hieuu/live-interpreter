"""Transcript data model: session details, journal records and the assembled transcript.

This package knows nothing about audio, engines or the user interface.
"""

from __future__ import annotations

import secrets
import string
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

SCHEMA_VERSION = 1
SOURCE_LABELS = {
    "system": "System",
    "app": "App",
    "mic": "Mic (me)",
    "mic-them": "Mic (them)",  # the other side, heard only by the microphone
    "file": "File",
}


class TranscriptError(Exception):
    """Stored transcript data cannot be read; the message names the file."""


def new_session_id(started_at: datetime) -> str:
    """Local start time plus four random characters: sorts by time, never collides."""
    alphabet = string.ascii_lowercase + string.digits
    suffix = "".join(secrets.choice(alphabet) for _ in range(4))
    return f"{started_at:%Y%m%d-%H%M%S}-{suffix}"


def default_title(started_at: datetime) -> str:
    return f"Session {started_at:%Y-%m-%d %H:%M}"


def duration(started_at: datetime, ended_at: datetime | None) -> str:
    if ended_at is None:
        return "live"
    seconds = int((ended_at - started_at).total_seconds())
    return f"{seconds // 60} min" if seconds >= 60 else f"{seconds} s"


def clock(ms: int) -> str:
    """Time since the start of the session as HH:MM:SS."""
    seconds = ms // 1000
    return f"{seconds // 3600:02}:{seconds % 3600 // 60:02}:{seconds % 60:02}"


@dataclass
class SessionInfo:
    """The content of `session.json`."""

    id: str
    title: str
    started_at: datetime
    ended_at: datetime | None = None
    source_lang: str = "en"
    target_lang: str = "vi"
    sources: list[dict[str, str]] = field(default_factory=list)
    engines: list[dict[str, Any]] = field(default_factory=list)
    recovered: bool = False

    def to_json(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            **asdict(self),
            "started_at": self.started_at.isoformat(timespec="seconds"),
            "ended_at": self.ended_at.isoformat(timespec="seconds") if self.ended_at else None,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> SessionInfo:
        try:
            if data["schema_version"] != SCHEMA_VERSION:
                raise TranscriptError(f"unsupported schema version {data['schema_version']}")
            ended = data["ended_at"]
            return cls(
                id=data["id"],
                title=data["title"],
                started_at=datetime.fromisoformat(data["started_at"]),
                ended_at=datetime.fromisoformat(ended) if ended else None,
                source_lang=data["source_lang"],
                target_lang=data["target_lang"],
                sources=list(data["sources"]),
                engines=list(data["engines"]),
                recovered=bool(data["recovered"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise TranscriptError(f"invalid session details: {exc!r}") from exc


# Journal records ----------------------------------------------------------------------------


@dataclass(frozen=True)
class SegmentRecord:
    id: int
    source: str
    start_ms: int
    end_ms: int
    text: str


@dataclass(frozen=True)
class TranslationRecord:
    id: int
    text: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class GapRecord:
    source: str
    start_ms: int
    end_ms: int
    reason: str


@dataclass(frozen=True)
class EngineRecord:
    from_ms: int
    endpoint: str
    profile: str
    asr: str
    mt: str | None


type Record = SegmentRecord | TranslationRecord | GapRecord | EngineRecord

RECORD_TYPES: dict[str, type[Record]] = {
    "segment": SegmentRecord,
    "translation": TranslationRecord,
    "gap": GapRecord,
    "engine": EngineRecord,
}
_TYPE_NAMES = {cls: name for name, cls in RECORD_TYPES.items()}


def record_to_json(record: Record) -> dict[str, Any]:
    data = {k: v for k, v in asdict(record).items() if v is not None or k == "mt"}
    return {"t": _TYPE_NAMES[type(record)], **data}


def record_from_json(data: dict[str, Any]) -> Record:
    data = dict(data)
    cls = RECORD_TYPES[data.pop("t")]
    return cls(**data)


# Assembled transcript -----------------------------------------------------------------------


@dataclass(frozen=True)
class Segment:
    id: int
    source: str
    start_ms: int
    end_ms: int
    text: str
    translation: str | None
    translation_error: str | None


@dataclass(frozen=True)
class Transcript:
    session: SessionInfo
    segments: list[Segment]  # by start time, across sources
    gaps: list[GapRecord]  # by start time
    engines: list[EngineRecord]  # in order of use


def assemble(session: SessionInfo, records: list[Record]) -> Transcript:
    """The transcript from session details and journal records; a pure function."""
    translations = {r.id: r for r in records if isinstance(r, TranslationRecord)}
    segments = []
    # A later record replaces the one with the same id: the speaker can become known afterwards
    for r in {r.id: r for r in records if isinstance(r, SegmentRecord)}.values():
        translation = translations.get(r.id)
        segments.append(
            Segment(
                id=r.id,
                source=r.source,
                start_ms=r.start_ms,
                end_ms=r.end_ms,
                text=r.text,
                translation=translation.text if translation else None,
                translation_error=translation.error if translation else "missing",
            )
        )
    segments.sort(key=lambda s: (s.start_ms, s.id))
    gaps = sorted((r for r in records if isinstance(r, GapRecord)), key=lambda g: g.start_ms)
    engines = [r for r in records if isinstance(r, EngineRecord)]
    return Transcript(session, segments, gaps, engines)
