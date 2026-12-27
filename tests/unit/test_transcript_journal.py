import json
import re
import statistics
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from live_interpreter.client.session import TranscriptRecorder
from live_interpreter.client.transcript.journal import (
    JOURNAL,
    SESSION,
    Journal,
    SessionWriter,
    read_journal,
    read_session,
    repair_journal,
)
from live_interpreter.client.transcript.model import (
    EngineRecord,
    GapRecord,
    Record,
    SegmentRecord,
    SessionInfo,
    TranscriptError,
    TranslationRecord,
    default_title,
    new_session_id,
)
from live_interpreter.protocol import Final

STARTED = datetime(2026, 12, 19, 14, 5, 2, tzinfo=timezone(timedelta(hours=7)))
RECORDS: list[Record] = [
    EngineRecord(from_ms=0, endpoint="local", profile="fake", asr="fake", mt=None),
    SegmentRecord(id=1, source="system", start_ms=4210, end_ms=7830, text="Good morning."),
    TranslationRecord(id=1, text="Chào buổi sáng."),
    GapRecord(source="system", start_ms=8000, end_ms=9000, reason="overload"),
    SegmentRecord(id=2, source="mic", start_ms=9100, end_ms=9650, text="Yes."),
    TranslationRecord(id=2, error="timeout"),
]


def new_info() -> SessionInfo:
    return SessionInfo(
        id=new_session_id(STARTED),
        title=default_title(STARTED),
        started_at=STARTED,
        sources=[{"source": "system"}],
    )


def test_session_identifier_and_default_title() -> None:
    assert re.fullmatch(r"20261219-140502-[a-z0-9]{4}", new_session_id(STARTED))
    assert new_session_id(STARTED) != new_session_id(STARTED)
    assert default_title(STARTED) == "Session 2026-12-19 14:05"


def test_journal_reads_back_what_was_written(tmp_path: Path) -> None:
    journal = Journal(tmp_path / JOURNAL)
    for record in RECORDS:
        journal.append(record)
    journal.close()
    assert read_journal(tmp_path / JOURNAL) == RECORDS
    # one JSON object per line, readable with any tool
    lines = (tmp_path / JOURNAL).read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[2]) == {"t": "translation", "id": 1, "text": "Chào buổi sáng."}


def test_torn_last_line_is_ignored_and_repaired(tmp_path: Path) -> None:
    path = tmp_path / JOURNAL
    journal = Journal(path)
    for record in RECORDS:
        journal.append(record)
    journal.close()
    data = path.read_bytes()
    path.write_bytes(data[: len(data) - 10])  # crash in the middle of the last write
    assert read_journal(path) == RECORDS[:-1]
    repair_journal(path)
    assert path.read_bytes().endswith(b"\n")
    journal = Journal(path)
    journal.append(RECORDS[-1])
    journal.close()
    assert read_journal(path) == RECORDS


def test_record_complete_but_for_its_newline_is_kept(tmp_path: Path) -> None:
    path = tmp_path / JOURNAL
    journal = Journal(path)
    journal.append(RECORDS[1])
    journal.close()
    path.write_bytes(path.read_bytes()[:-1])
    assert read_journal(path) == [RECORDS[1]]


def test_corrupt_line_in_the_middle_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / JOURNAL
    path.write_text('{"t": "segment"}\n{"t": "gap"', encoding="utf-8")
    with pytest.raises(TranscriptError, match="line 1"):
        read_journal(path)


def test_a_live_journal_is_locked(tmp_path: Path) -> None:
    journal = Journal(tmp_path / JOURNAL)
    with pytest.raises(TranscriptError, match="in use"):
        Journal(tmp_path / JOURNAL)
    journal.close()
    Journal(tmp_path / JOURNAL).close()


def test_append_time_does_not_grow_with_journal_size(tmp_path: Path) -> None:
    journal = Journal(tmp_path / JOURNAL)
    record = SegmentRecord(id=1, source="system", start_ms=0, end_ms=1000, text="word " * 20)

    def median_append_s() -> float:
        times = []
        for _ in range(100):
            started = time.perf_counter()
            journal.append(record)
            times.append(time.perf_counter() - started)
        return statistics.median(times)

    small = median_append_s()
    with (tmp_path / JOURNAL).open("ab") as grow:  # about 30 MB, like many hours of speech
        grow.write(b'{"t": "segment", "id": 1, "source": "system", "text": "x"}\n' * 500_000)
    large = median_append_s()
    journal.close()
    assert large < small * 3 + 0.002, (small, large)


def test_session_directory_is_created_with_the_first_segment(tmp_path: Path) -> None:
    info = new_info()
    writer = SessionWriter(tmp_path, info)
    writer.append(RECORDS[0])  # engine record before any speech
    assert not (tmp_path / info.id).exists()
    for record in RECORDS[1:]:
        writer.append(record)
    directory = tmp_path / info.id
    assert read_journal(directory / JOURNAL) == RECORDS  # written within the call
    live = read_session(directory)
    assert live.ended_at is None and live.title == "Session 2026-12-19 14:05"
    ended = STARTED + timedelta(minutes=30)
    assert writer.finish(ended) == directory
    stored = read_session(directory)
    assert stored.ended_at == ended
    assert stored.engines == [
        {"from_ms": 0, "endpoint": "local", "profile": "fake", "asr": "fake", "mt": None}
    ]
    assert json.loads((directory / SESSION).read_text())["schema_version"] == 1


def test_the_transcript_keeps_both_sides(tmp_path: Path) -> None:
    writer = SessionWriter(tmp_path, new_info())
    recorder = TranscriptRecorder(writer)
    theirs = Final(seg=1, start_ms=0, end_ms=900, text="Any news?", committed_ms=900)
    recorder.on_event("system", theirs)
    recorder.on_event(
        "mic", Final(seg=2, start_ms=1000, end_ms=1900, text="Not yet.", committed_ms=1900)
    )
    assert writer.finish(STARTED) is not None
    kept = read_journal(writer.directory / JOURNAL)
    assert [(r.source, r.text) for r in kept if isinstance(r, SegmentRecord)] == [
        ("system", "Any news?"),
        ("mic", "Not yet."),
    ]


def test_session_without_segments_leaves_nothing(tmp_path: Path) -> None:
    writer = SessionWriter(tmp_path, new_info())
    writer.append(RECORDS[0])
    writer.append(GapRecord(source="system", start_ms=0, end_ms=1000, reason="overload"))
    assert writer.finish(STARTED) is None
    assert list(tmp_path.iterdir()) == []
