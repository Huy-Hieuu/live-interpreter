"""Saved sessions: lookup, exports, recovery and history. History is a directory scan."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .export_json import export_json
from .export_md import export_markdown
from .journal import JOURNAL, read_journal, read_session
from .model import Transcript, TranscriptError, assemble

TRANSCRIPT_JSON = "transcript.json"
TRANSCRIPT_MD = "transcript.md"


class SessionNotFound(TranscriptError):
    pass


def sessions_dir(data_dir: Path) -> Path:
    return data_dir / "sessions"


def find_session(root: Path, session_id: str) -> Path:
    directory = root / session_id
    if "/" in session_id or session_id.startswith(".") or not (directory / JOURNAL).is_file():
        raise SessionNotFound(f"session {session_id} not found")
    return directory


def load_transcript(directory: Path) -> Transcript:
    return assemble(read_session(directory), read_journal(directory / JOURNAL))


def _write_text(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_exports(directory: Path) -> tuple[Path, Path]:
    """(Re)generate both exports from session.json and the journal."""
    transcript = load_transcript(directory)
    md, js = directory / TRANSCRIPT_MD, directory / TRANSCRIPT_JSON
    _write_text(md, export_markdown(transcript))
    _write_text(js, json.dumps(export_json(transcript), ensure_ascii=False, indent=2) + "\n")
    return md, js
