"""`transcript.json`: the documented, versioned machine-readable export."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from .model import SCHEMA_VERSION, Transcript, TranscriptError


def export_json(transcript: Transcript) -> dict[str, Any]:
    session = transcript.session.to_json()
    del session["schema_version"]
    session["engines"] = [asdict(e) for e in transcript.engines]
    segments = []
    for s in transcript.segments:
        segment: dict[str, Any] = {
            "id": s.id,
            "source": s.source,
            "start_ms": s.start_ms,
            "end_ms": s.end_ms,
            "text": s.text,
            "translation": s.translation,
        }
        if s.translation_error is not None:
            segment["translation_error"] = s.translation_error
        segments.append(segment)
    return {
        "schema_version": SCHEMA_VERSION,
        "session": session,
        "segments": segments,
        "gaps": [asdict(g) for g in transcript.gaps],
    }


# Validation of the documented structure -------------------------------------------------------

_SESSION = {
    "id": str,
    "title": str,
    "started_at": str,
    "ended_at": (str, type(None)),
    "source_lang": str,
    "target_lang": str,
    "sources": list,
    "engines": list,
    "recovered": bool,
}
_SEGMENT = {
    "id": int,
    "source": str,
    "start_ms": int,
    "end_ms": int,
    "text": str,
    "translation": (str, type(None)),
}
_OPTIONAL_SEGMENT = {"translation_error": str}
_GAP = {"source": str, "start_ms": int, "end_ms": int, "reason": str}
_ENGINE = {"from_ms": int, "endpoint": str, "profile": str, "asr": str, "mt": (str, type(None))}
_SOURCES = {"system", "app", "mic", "file"}
_TRANSCRIPT = {"schema_version": int, "session": dict, "segments": list, "gaps": list}


def _check(
    where: str, data: Any, fields: dict[str, Any], optional: dict[str, Any] | None = None
) -> None:
    if not isinstance(data, dict):
        raise TranscriptError(f"{where} must be an object")
    allowed = fields | (optional or {})
    for key, kind in allowed.items():
        if key not in data:
            if key in fields:
                raise TranscriptError(f"{where}.{key} is missing")
            continue
        value = data[key]
        if (isinstance(value, bool) and kind is int) or not isinstance(value, kind):
            raise TranscriptError(f"{where}.{key} has the wrong type")
    if extra := data.keys() - allowed.keys():
        raise TranscriptError(f"{where} has unknown fields: {', '.join(sorted(extra))}")


def validate(data: Any) -> None:
    """Raise TranscriptError when `data` does not follow transcript.json version 1."""
    _check("transcript", data, _TRANSCRIPT)
    if data["schema_version"] != SCHEMA_VERSION:
        raise TranscriptError(f"schema_version must be {SCHEMA_VERSION}")
    _check("session", data["session"], _SESSION)
    for i, engine in enumerate(data["session"]["engines"]):
        _check(f"session.engines[{i}]", engine, _ENGINE)
    for i, segment in enumerate(data["segments"]):
        _check(f"segments[{i}]", segment, _SEGMENT, _OPTIONAL_SEGMENT)
        if segment["source"] not in _SOURCES:
            raise TranscriptError(f"segments[{i}].source is not one of {sorted(_SOURCES)}")
        if segment["translation"] is None and "translation_error" not in segment:
            raise TranscriptError(f"segments[{i}] has neither translation nor translation_error")
    for i, gap in enumerate(data["gaps"]):
        _check(f"gaps[{i}]", gap, _GAP)
