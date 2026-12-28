"""Saved sessions: lookup, exports, recovery and history. History is a directory scan."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .export_json import export_json
from .export_md import export_markdown
from .journal import (
    BUILDING_SUFFIX,
    JOURNAL,
    SESSION,
    lock,
    read_journal,
    read_session,
    repair_journal,
    write_json,
)
from .model import (
    EngineRecord,
    SegmentRecord,
    SessionInfo,
    Transcript,
    TranscriptError,
    assemble,
)

TRANSCRIPT_JSON = "transcript.json"
TRANSCRIPT_MD = "transcript.md"
SESSION_ID = re.compile(r"\d{8}-\d{6}-[a-z0-9]{4}")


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


def write_text(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_exports(directory: Path) -> tuple[Path, Path]:
    """(Re)generate both exports from session.json and the journal."""
    transcript = load_transcript(directory)
    md, js = directory / TRANSCRIPT_MD, directory / TRANSCRIPT_JSON
    write_text(md, export_markdown(transcript))
    write_text(js, json.dumps(export_json(transcript), ensure_ascii=False, indent=2) + "\n")
    return md, js


def open_file(path: Path) -> None:
    """Open a file in the default application. Raises OSError when it cannot be opened."""
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    try:
        subprocess.run([opener, str(path)], check=True)
    except subprocess.CalledProcessError as exc:
        raise OSError(f"cannot open {path}: {exc}") from exc


def open_markdown(directory: Path) -> None:
    """Open the Markdown transcript in the default application, writing it first if a
    crash left it out. Raises OSError when it cannot be opened."""
    markdown = directory / TRANSCRIPT_MD
    if not markdown.is_file():
        write_exports(directory)
    open_file(markdown)


def _session_dirs(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and SESSION_ID.fullmatch(p.name))


def recover(directory: Path) -> bool:
    """Finalise a session that was never stopped; True if it was recovered.

    Live sessions hold a lock on their journal and are left alone. A session that was
    stopped but whose exports were not written gets them now.
    """
    journal = directory / JOURNAL
    with journal.open("rb") as file:
        if not lock(file):
            return False  # live in another process
        info = read_session(directory)
        if info.ended_at is not None:
            if not all((directory / name).is_file() for name in (TRANSCRIPT_MD, TRANSCRIPT_JSON)):
                write_exports(directory)
            return False
        repair_journal(journal)
        records = read_journal(journal)
        if not any(isinstance(r, SegmentRecord) for r in records):
            shutil.rmtree(directory)
            return False
        # The last write is the best estimate of the end; the audio timeline bounds it below.
        last_write = datetime.fromtimestamp(journal.stat().st_mtime).astimezone()
        last_audio = info.started_at + timedelta(
            milliseconds=max(r.end_ms for r in records if isinstance(r, SegmentRecord))
        )
        info.ended_at = max(last_write, last_audio)
        info.recovered = True
        info.engines = [asdict(r) for r in records if isinstance(r, EngineRecord)]
        write_json(directory / SESSION, info.to_json())
        write_exports(directory)
        return True


def is_live(directory: Path) -> bool:
    """True while a client is writing the session."""
    with (directory / JOURNAL).open("rb") as file:
        return not lock(file)


@dataclass(frozen=True)
class SessionSummary:
    info: SessionInfo
    segments: int


def list_sessions(root: Path) -> list[SessionSummary]:
    """All saved sessions, newest first."""
    summaries = [
        SessionSummary(
            read_session(d),
            sum(isinstance(r, SegmentRecord) for r in read_journal(d / JOURNAL)),
        )
        for d in _session_dirs(root)
    ]
    summaries.sort(key=lambda s: (s.info.started_at, s.info.id), reverse=True)
    return summaries


def _not_live(directory: Path) -> None:
    if is_live(directory):
        raise TranscriptError(f"session {directory.name} is still running; stop it first")


def rename(directory: Path, title: str) -> None:
    """Change the title and regenerate the exports with it."""
    _not_live(directory)
    info = read_session(directory)
    info.title = title
    write_json(directory / SESSION, info.to_json())
    write_exports(directory)


def delete(directory: Path) -> None:
    """Remove every file of the session."""
    _not_live(directory)
    shutil.rmtree(directory)


def recover_all(root: Path) -> list[str]:
    """Recover every unfinished session; their identifiers."""
    if root.is_dir():
        # Left over from a crash while a session was being created: no records inside.
        # Recent ones may belong to a client that is creating its session right now.
        stale = time.time() - 60
        for building in root.glob(f".*{BUILDING_SUFFIX}"):
            if building.stat().st_mtime < stale:
                shutil.rmtree(building)
    return [d.name for d in _session_dirs(root) if recover(d)]
