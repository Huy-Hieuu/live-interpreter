"""`li sessions`, `show`, `open`, `rename` and `delete` on synthetic sessions."""

import json
import os
import stat
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from live_interpreter.cli import main
from live_interpreter.client.transcript.history import write_exports
from live_interpreter.client.transcript.journal import SessionWriter
from live_interpreter.client.transcript.model import (
    SegmentRecord,
    SessionInfo,
    TranslationRecord,
    default_title,
)

TZ = timezone(timedelta(hours=7))
DAY = datetime(2026, 12, 19, 9, 0, tzinfo=TZ)


def make_session(
    root: Path, sid: str, started: datetime, segments: int, length: timedelta | None
) -> Path:
    writer = SessionWriter(
        root, SessionInfo(id=sid, title=default_title(started), started_at=started)
    )
    for i in range(1, segments + 1):
        writer.append(SegmentRecord(i, "system", i * 1000, i * 1000 + 800, f"Sentence {i}."))
        writer.append(TranslationRecord(i, text=f"Câu {i}."))
    if length is None:  # the client crashed: the session was never stopped
        assert writer.journal is not None
        writer.journal.close()
    else:
        writer.finish(started + length)
        write_exports(writer.directory)
    return writer.directory


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("LI_CONFIG", raising=False)
    config = tmp_path / "config.toml"
    config.write_text(f'[client]\ndata_dir = "{tmp_path / "data"}"\n')
    return config


def sessions_root(config: Path) -> Path:
    return config.parent / "data" / "sessions"


def li(config: Path, *args: str) -> int:
    return main(["--config", str(config), *args])


def three_sessions(config: Path) -> list[Path]:
    root = sessions_root(config)
    return [
        make_session(root, "20261219-090000-aaaa", DAY, 1, timedelta(minutes=30)),
        make_session(root, "20261219-110000-bbbb", DAY + timedelta(hours=2), 3, None),
        make_session(
            root, "20261219-100000-cccc", DAY + timedelta(hours=1), 2, timedelta(seconds=45)
        ),
    ]


def test_empty_list_is_not_an_error(data: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert li(data, "sessions") == 0
    assert capsys.readouterr().out == "No sessions yet.\n"


def test_list_is_newest_first_with_details(data: Path, capsys: pytest.CaptureFixture[str]) -> None:
    three_sessions(data)
    assert li(data, "sessions") == 0
    captured = capsys.readouterr()
    lines = captured.out.splitlines()
    assert [line.split()[0] for line in lines] == [
        "20261219-110000-bbbb",
        "20261219-100000-cccc",
        "20261219-090000-aaaa",
    ]
    assert lines[1].split() == [
        "20261219-100000-cccc", "2026-12-19", "10:00", "45", "s", "2", "segments",
        "Session", "2026-12-19", "10:00",
    ]  # fmt: skip
    assert "30 min" in lines[2] and "1 segments" in lines[2]
    # the crashed session was recovered and is marked
    assert lines[0].endswith("Session 2026-12-19 11:00 (recovered)")
    assert "3 segments" in lines[0]
    assert "recovered unfinished session 20261219-110000-bbbb" in captured.err


def test_show_prints_original_and_translation(
    data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    three_sessions(data)
    assert li(data, "show", "20261219-100000-cccc") == 0
    out = capsys.readouterr().out
    assert out.startswith("# Session 2026-12-19 10:00\n")
    assert "**[00:00:02] System**\nSentence 2.\n> Câu 2." in out


@pytest.mark.parametrize("command", ["show", "open", "rename", "delete", "export"])
def test_unknown_identifier_is_reported_and_nothing_changes(
    data: Path, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    three_sessions(data)
    assert li(data, "sessions") == 0  # recovers the crashed session first
    before = sorted(str(p) for p in sessions_root(data).rglob("*"))
    extra = ["New title"] if command == "rename" else ["--yes"] if command == "delete" else []
    assert li(data, command, "20200101-000000-none", *extra) == 1
    assert "session 20200101-000000-none not found" in capsys.readouterr().err
    assert sorted(str(p) for p in sessions_root(data).rglob("*")) == before


def test_rename_shows_in_list_and_exports(data: Path, capsys: pytest.CaptureFixture[str]) -> None:
    directory = three_sessions(data)[0]
    assert li(data, "rename", directory.name, "Design review") == 0
    assert li(data, "sessions") == 0
    assert capsys.readouterr().out.splitlines()[-1].endswith("Design review")
    assert (directory / "transcript.md").read_text(encoding="utf-8").startswith("# Design review\n")
    exported = json.loads((directory / "transcript.json").read_text(encoding="utf-8"))
    assert exported["session"]["title"] == "Design review"
    assert [s["text"] for s in exported["segments"]] == ["Sentence 1."]


def test_live_session_cannot_be_renamed_or_deleted(
    data: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = sessions_root(data)
    writer = SessionWriter(
        root, SessionInfo(id="20261219-120000-live", title="Live", started_at=DAY)
    )
    writer.append(SegmentRecord(1, "system", 0, 800, "Hello."))
    assert li(data, "rename", writer.directory.name, "Other") == 1
    assert li(data, "delete", writer.directory.name, "--yes") == 1
    assert "still running" in capsys.readouterr().err
    assert writer.directory.is_dir()
    writer.finish(DAY + timedelta(minutes=1))


def test_delete_asks_and_keeps_everything_without_confirmation(
    data: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = three_sessions(data)[0]
    files = sorted(p.name for p in directory.iterdir())
    prompts: list[str] = []
    monkeypatch.setattr("builtins.input", lambda prompt: prompts.append(prompt) or "n")
    assert li(data, "delete", directory.name) == 0
    assert "Not deleted." in capsys.readouterr().out
    assert sorted(p.name for p in directory.iterdir()) == files
    assert prompts == [
        f"Delete session {directory.name} (Session 2026-12-19 09:00) and all its files? [y/N] "
    ]

    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    assert li(data, "delete", directory.name) == 0
    assert not directory.exists()
    capsys.readouterr()
    assert li(data, "sessions") == 0
    assert directory.name not in capsys.readouterr().out


def test_delete_with_yes_does_not_ask(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    directory = three_sessions(data)[2]

    def no_prompt(prompt: str) -> str:
        raise AssertionError("asked for confirmation")

    monkeypatch.setattr("builtins.input", no_prompt)
    assert li(data, "delete", directory.name, "--yes") == 0
    assert not directory.exists()


def test_open_hands_the_markdown_file_to_the_default_application(
    data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = three_sessions(data)[0]
    (directory / "transcript.md").unlink()  # regenerated when missing
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "opened.txt"
    opener = bin_dir / ("open" if sys.platform == "darwin" else "xdg-open")
    opener.write_text(f'#!/bin/sh\necho "$1" > "{log}"\n')
    opener.chmod(opener.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    assert li(data, "open", directory.name) == 0
    assert log.read_text().strip() == str(directory / "transcript.md")
    assert (directory / "transcript.md").is_file()
