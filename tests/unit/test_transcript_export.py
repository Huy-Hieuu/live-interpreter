"""Markdown and JSON exports against golden files; all content is synthetic."""

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from live_interpreter.client.transcript.export_json import export_json, validate
from live_interpreter.client.transcript.export_md import export_markdown
from live_interpreter.client.transcript.history import (
    TRANSCRIPT_JSON,
    TRANSCRIPT_MD,
    write_exports,
)
from live_interpreter.client.transcript.journal import SessionWriter
from live_interpreter.client.transcript.model import (
    EngineRecord,
    GapRecord,
    Record,
    SegmentRecord,
    SessionInfo,
    Transcript,
    TranscriptError,
    TranslationRecord,
    assemble,
)

GOLDEN = Path(__file__).parent / "golden"
ROOT = Path(__file__).parents[2]
STARTED = datetime(2026, 12, 19, 14, 5, 2, tzinfo=timezone(timedelta(hours=7)))

SESSION = SessionInfo(
    id="20261219-140502-k3fq",
    title="Weekly planning",
    started_at=STARTED,
    ended_at=STARTED + timedelta(minutes=15, seconds=30),
    sources=[{"source": "system"}, {"source": "mic"}],
)
RECORDS: list[Record] = [
    EngineRecord(from_ms=0, endpoint="gpu", profile="gpu", asr="whisper-a", mt="llm-b"),
    SegmentRecord(1, "system", 4210, 7830, "Good morning, can everyone hear me?"),
    SegmentRecord(2, "mic", 8400, 9650, "Yes, loud and clear."),
    TranslationRecord(1, text="Chào buổi sáng, mọi người có nghe rõ tôi không?"),
    TranslationRecord(2, error="timeout"),
    GapRecord("system", 600_000, 615_000, "engine_unavailable"),
    EngineRecord(from_ms=615_000, endpoint="local", profile="mac", asr="whisper-c", mt=None),
    # the mic segment arrives first but starts later: exports order by start time
    SegmentRecord(3, "mic", 616_500, 617_400, "Sorry, go on."),
    SegmentRecord(4, "system", 615_200, 618_000, "Let us look at the numbers."),
    TranslationRecord(3, text="Xin lỗi, nói tiếp đi."),
    # segment 4 has no translation record: the session ended first
]


def transcript() -> Transcript:
    return assemble(SESSION, RECORDS)


def test_markdown_matches_golden() -> None:
    assert export_markdown(transcript()) == (GOLDEN / "transcript.md").read_text(encoding="utf-8")


def test_json_matches_golden_and_is_valid() -> None:
    data = export_json(transcript())
    validate(data)
    golden = json.loads((GOLDEN / "transcript.json").read_text(encoding="utf-8"))
    assert data == golden


def test_both_exports_hold_the_same_segments_in_the_same_order() -> None:
    data = export_json(transcript())
    markdown = export_markdown(transcript())
    md_texts = [
        lines[1]
        for block in markdown.split("\n\n")
        if (lines := block.splitlines())[0].startswith("**[")
    ]
    assert md_texts == [s["text"] for s in data["segments"]]
    assert [s["id"] for s in data["segments"]] == [1, 2, 4, 3]


def test_exports_are_written_from_the_stored_session(tmp_path: Path) -> None:
    writer = SessionWriter(tmp_path, SessionInfo(**{**SESSION.__dict__, "ended_at": None}))
    for record in RECORDS:
        writer.append(record)
    assert SESSION.ended_at is not None
    directory = writer.finish(SESSION.ended_at)
    assert directory is not None
    write_exports(directory)
    assert (directory / TRANSCRIPT_MD).read_text(encoding="utf-8") == export_markdown(transcript())
    stored = json.loads((directory / TRANSCRIPT_JSON).read_text(encoding="utf-8"))
    assert stored == export_json(transcript())


def test_documented_example_is_valid() -> None:
    doc = (ROOT / "docs" / "transcript-format.md").read_text(encoding="utf-8")
    examples = re.findall(r"```json\n(.*?)```", doc, re.DOTALL)
    assert examples
    validate(json.loads(examples[0]))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d.update(schema_version=2), "schema_version"),
        (lambda d: d["segments"][0].pop("text"), r"segments\[0\]\.text is missing"),
        (lambda d: d["segments"][0].update(start_ms="1"), "wrong type"),
        (lambda d: d["segments"][2].pop("translation_error"), "neither"),
        (lambda d: d["gaps"][0].update(extra=1), "unknown fields"),
        (lambda d: d["segments"][0].update(source="radio"), "source"),
    ],
)
def test_validation_rejects_broken_documents(
    change: Callable[[dict[str, Any]], object], message: str
) -> None:
    data = export_json(transcript())
    change(data)
    with pytest.raises(TranscriptError, match=message):
        validate(data)


def test_export_command_regenerates_files_and_reports_unknown_ids(tmp_path: Path) -> None:
    writer = SessionWriter(tmp_path / "data" / "sessions", SESSION)
    for record in RECORDS:
        writer.append(record)
    writer.finish(STARTED + timedelta(minutes=15, seconds=30))
    config = tmp_path / "config.toml"
    config.write_text(f'[client]\ndata_dir = "{tmp_path / "data"}"\n')
    env = {k: v for k, v in os.environ.items() if k != "LI_CONFIG"}

    def li(*args: str) -> subprocess.CompletedProcess[str]:
        command = [sys.executable, "-m", "live_interpreter", "--config", str(config), *args]
        return subprocess.run(command, capture_output=True, text=True, env=env)

    ok = li("export", SESSION.id)
    assert ok.returncode == 0, ok.stderr
    directory = tmp_path / "data" / "sessions" / SESSION.id
    assert ok.stdout.split() == [str(directory / TRANSCRIPT_MD), str(directory / TRANSCRIPT_JSON)]
    assert (directory / TRANSCRIPT_MD).read_text(encoding="utf-8") == export_markdown(transcript())
    missing = li("export", "20200101-000000-none")
    assert missing.returncode == 1
    assert "session 20200101-000000-none not found" in missing.stderr
