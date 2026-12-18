"""The journal (append-only source of truth) and the writer of a live session directory."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, BinaryIO

from .model import (
    EngineRecord,
    Record,
    SegmentRecord,
    SessionInfo,
    TranscriptError,
    record_from_json,
    record_to_json,
)

JOURNAL = "journal.jsonl"
SESSION = "session.json"
BUILDING_SUFFIX = ".new"  # hidden directory of a session being created; never holds records


def write_json(path: Path, data: Any) -> None:
    """Replace a JSON file atomically, so a crash leaves the old or the new content."""
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2)
        out.write("\n")
        out.flush()
        os.fsync(out.fileno())
    os.replace(tmp, path)


def lock(file: BinaryIO) -> bool:
    """Take the live-session lock on an open journal; False when another process holds it."""
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


class Journal:
    """Appends records, each flushed to disk before `append` returns.

    The cost of an append does not depend on the size of the journal.
    While open, the journal holds a lock that marks its session as live.
    """

    def __init__(self, path: Path) -> None:
        self.file = path.open("ab")
        if not lock(self.file):
            self.file.close()
            raise TranscriptError(f"{path} is in use by another process")

    def append(self, record: Record) -> None:
        line = json.dumps(record_to_json(record), ensure_ascii=False) + "\n"
        self.file.write(line.encode())
        self.file.flush()
        os.fsync(self.file.fileno())

    def close(self) -> None:
        self.file.close()


def read_journal(path: Path) -> list[Record]:
    """All records; a torn last line from a crash in the middle of a write is ignored."""
    *lines, last = path.read_bytes().split(b"\n")
    records = []
    for number, line in enumerate(lines, 1):
        try:
            records.append(record_from_json(json.loads(line)))
        except (ValueError, KeyError, TypeError) as exc:
            raise TranscriptError(f"{path}: line {number} is not a valid record") from exc
    if last:  # written without its newline: complete only if it parses
        with contextlib.suppress(ValueError, KeyError, TypeError):
            records.append(record_from_json(json.loads(last)))
    return records


def repair_journal(path: Path) -> None:
    """Cut a torn last line, so the journal ends with a complete record."""
    data = path.read_bytes()
    end = data.rfind(b"\n") + 1
    if end != len(data):
        with path.open("r+b") as file:
            file.truncate(end)


def read_session(directory: Path) -> SessionInfo:
    try:
        data = json.loads((directory / SESSION).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise TranscriptError(f"cannot read {directory / SESSION}: {exc}") from exc
    return SessionInfo.from_json(data)


class SessionWriter:
    """Writes one live session.

    The directory is created with the first segment, so a session without speech leaves
    nothing behind, even after a crash. Records that come before it are held until then.
    """

    def __init__(self, sessions_dir: Path, info: SessionInfo) -> None:
        self.directory = sessions_dir / info.id
        self.info = info
        self.pending: list[Record] = []
        self.journal: Journal | None = None

    @property
    def has_segments(self) -> bool:
        return self.journal is not None

    def append(self, record: Record) -> None:
        if isinstance(record, EngineRecord):
            self.info.engines.append(asdict(record))
        if self.journal is None:
            if not isinstance(record, SegmentRecord):
                self.pending.append(record)
                return
            # Built under a hidden name and renamed once its journal is locked, so a
            # session directory is never seen without its details and its lock.
            building = self.directory.with_name(f".{self.info.id}{BUILDING_SUFFIX}")
            building.mkdir(parents=True)
            write_json(building / SESSION, self.info.to_json())
            self.journal = Journal(building / JOURNAL)
            building.rename(self.directory)
            for held in self.pending:
                self.journal.append(held)
            self.pending.clear()
        self.journal.append(record)

    def finish(self, ended_at: datetime) -> Path | None:
        """Record the end time and release the session; its directory, if one was created."""
        if self.journal is None:
            return None
        self.info.ended_at = ended_at
        write_json(self.directory / SESSION, self.info.to_json())
        self.journal.close()
        return self.directory
