"""Sessions saved by `li start --no-ui`: exports, interrupts, crashes and silent runs."""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from support import silence, tone, write_config, write_wav

from live_interpreter.client.transcript.journal import read_journal
from live_interpreter.client.transcript.model import SegmentRecord

SENTENCE = tone(3.2, amplitude=0.52) + silence(0.8)  # one eight-word sentence per 4 s


def env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k not in ("LI_ENGINE_TOKEN", "LI_CONFIG")}


def li_command(config: Path, *args: str) -> list[str]:
    return [sys.executable, "-m", "live_interpreter", "--config", str(config), *args]


def li(config: Path, *args: str) -> subprocess.CompletedProcess[str]:
    command = li_command(config, *args)
    return subprocess.run(command, capture_output=True, text=True, env=env(), timeout=60)


def session_dirs(tmp_path: Path) -> list[Path]:
    root = tmp_path / "data" / "sessions"
    return sorted(p for p in root.iterdir() if not p.name.startswith(".")) if root.exists() else []


def no_managed_engine_left(config: Path) -> bool:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        ps = subprocess.run(["ps", "-axo", "command="], capture_output=True, text=True).stdout
        if not any("--managed" in line and str(config) in line for line in ps.splitlines()):
            return True
        time.sleep(0.1)
    return False


def start_live(config: Path, audio: Path) -> subprocess.Popen[str]:
    proc = subprocess.Popen(
        li_command(config, "start", "--file", str(audio), "--no-ui"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env(),
    )
    guard = threading.Timer(60, proc.kill)  # never hang the suite
    guard.daemon = True
    guard.start()
    return proc


def wait_for_line(proc: subprocess.Popen[str], prefix: str) -> None:
    assert proc.stdout is not None
    for line in proc.stdout:
        if line.startswith(prefix):
            return
    raise AssertionError(f"no line starting with {prefix!r}")


def test_headless_run_saves_both_exports(tmp_path: Path) -> None:
    config = write_config(tmp_path)
    audio = write_wav(tmp_path / "speech.wav", SENTENCE * 3)
    result = li(config, "start", "--file", str(audio), "--no-ui", "--fast", "--title", "Demo")
    assert result.returncode == 0, result.stderr
    [directory] = session_dirs(tmp_path)
    assert f"transcript saved: {directory / 'transcript.md'}" in result.stderr
    data = json.loads((directory / "transcript.json").read_text(encoding="utf-8"))
    assert data["session"]["title"] == "Demo"
    assert data["session"]["ended_at"] and not data["session"]["recovered"]
    assert data["session"]["sources"] == [{"source": "file"}]
    assert [e["profile"] for e in data["session"]["engines"]] == ["fake"]
    assert [s["text"].split()[0] for s in data["segments"]] == ["n1", "n9", "n17"]
    assert all(s["source"] == "file" and s["translation"] for s in data["segments"])
    markdown = (directory / "transcript.md").read_text(encoding="utf-8")
    assert markdown.startswith("# Demo\n")
    assert "**[00:00:04] File**\nn9 n10" in markdown


def test_interrupt_stops_in_order_and_saves(tmp_path: Path) -> None:
    config = write_config(tmp_path)
    audio = write_wav(tmp_path / "long.wav", SENTENCE * 10)
    proc = start_live(config, audio)
    wait_for_line(proc, "final #1 ")
    proc.send_signal(signal.SIGINT)
    assert proc.wait(timeout=20) == 0
    [directory] = session_dirs(tmp_path)
    data = json.loads((directory / "transcript.json").read_text(encoding="utf-8"))
    assert len(data["segments"]) >= 1 and not data["session"]["recovered"]
    assert data["segments"][0]["translation"]
    assert no_managed_engine_left(config)


def test_killed_client_leaves_a_recoverable_session(tmp_path: Path) -> None:
    config = write_config(tmp_path)
    audio = write_wav(tmp_path / "long.wav", SENTENCE * 10)
    proc = start_live(config, audio)
    wait_for_line(proc, "final #2 ")
    # The segment is on disk within one second of the final event.
    deadline = time.monotonic() + 1
    while True:
        dirs = session_dirs(tmp_path)
        records = read_journal(dirs[0] / "journal.jsonl") if dirs else []
        if sum(isinstance(r, SegmentRecord) for r in records) >= 2:
            break
        assert time.monotonic() < deadline, "segment not journaled within 1 s"
        time.sleep(0.02)
    proc.kill()
    proc.wait()
    assert no_managed_engine_left(config)  # the engine follows its client

    [crashed] = session_dirs(tmp_path)
    assert json.loads((crashed / "session.json").read_text())["ended_at"] is None
    quiet = write_wav(tmp_path / "quiet.wav", silence(2))
    result = li(config, "start", "--file", str(quiet), "--no-ui", "--fast")
    assert result.returncode == 0, result.stderr
    assert f"recovered unfinished session {crashed.name}" in result.stderr
    assert session_dirs(tmp_path) == [crashed]  # the silent run kept nothing
    data = json.loads((crashed / "transcript.json").read_text(encoding="utf-8"))
    assert data["session"]["recovered"] and data["session"]["ended_at"]
    assert [s["text"].split()[0] for s in data["segments"]][:2] == ["n1", "n9"]
    assert "Recovered" in (crashed / "transcript.md").read_text(encoding="utf-8")


def test_silent_run_leaves_no_directory(tmp_path: Path) -> None:
    config = write_config(tmp_path)
    audio = write_wav(tmp_path / "quiet.wav", silence(3))
    result = li(config, "start", "--file", str(audio), "--no-ui", "--fast")
    assert result.returncode == 0, result.stderr
    assert "nothing was saved" in result.stderr
    assert session_dirs(tmp_path) == []
    root = tmp_path / "data" / "sessions"
    assert not root.exists() or list(root.iterdir()) == []
