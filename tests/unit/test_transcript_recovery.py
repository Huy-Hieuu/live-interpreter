import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from live_interpreter.client.transcript.history import recover_all
from live_interpreter.client.transcript.journal import JOURNAL, SessionWriter, read_session
from live_interpreter.client.transcript.model import (
    EngineRecord,
    SegmentRecord,
    SessionInfo,
    default_title,
    new_session_id,
)

STARTED = datetime(2026, 12, 19, 14, 5, 2, tzinfo=timezone(timedelta(hours=7)))


def live_writer(root: Path) -> SessionWriter:
    info = SessionInfo(id=new_session_id(STARTED), title=default_title(STARTED), started_at=STARTED)
    writer = SessionWriter(root, info)
    writer.append(EngineRecord(from_ms=0, endpoint="local", profile="fake", asr="fake", mt=None))
    writer.append(SegmentRecord(1, "system", 0, 1000, "Hello there."))
    return writer


def test_live_session_is_left_alone_and_crashed_one_is_recovered(tmp_path: Path) -> None:
    writer = live_writer(tmp_path)
    assert recover_all(tmp_path) == []  # its journal is locked by a live writer
    assert read_session(writer.directory).ended_at is None

    assert writer.journal is not None
    writer.journal.close()  # the process died without stopping the session
    with (writer.directory / JOURNAL).open("ab") as journal:
        journal.write(b'{"t": "translation", "id": 1, "te')  # torn last write
    assert recover_all(tmp_path) == [writer.directory.name]
    info = read_session(writer.directory)
    assert info.recovered and info.ended_at is not None
    assert info.engines == [
        {"from_ms": 0, "endpoint": "local", "profile": "fake", "asr": "fake", "mt": None}
    ]
    data = json.loads((writer.directory / "transcript.json").read_text(encoding="utf-8"))
    assert [s["text"] for s in data["segments"]] == ["Hello there."]
    assert recover_all(tmp_path) == []  # only once


def test_stopped_session_missing_its_exports_gets_them(tmp_path: Path) -> None:
    writer = live_writer(tmp_path)
    directory = writer.finish(STARTED + timedelta(minutes=1))
    assert directory is not None
    assert recover_all(tmp_path) == []
    assert (directory / "transcript.md").is_file() and (directory / "transcript.json").is_file()
    assert not read_session(directory).recovered


def test_stale_half_created_session_is_removed(tmp_path: Path) -> None:
    stale = tmp_path / ".20261219-140502-abcd.new"
    stale.mkdir()
    (stale / "session.json").write_text("{}")
    old = time.time() - 3600
    os.utime(stale, (old, old))
    fresh = tmp_path / ".20261219-140503-abcd.new"
    fresh.mkdir()
    assert recover_all(tmp_path) == []
    assert not stale.exists() and fresh.exists()
