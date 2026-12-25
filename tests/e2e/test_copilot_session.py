"""A session with the copilot: a stub model on this Mac, one that fails, and one that never
answers. Captions and transcript must be the same as without it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from support import copilot_config, silence, tone, write_wav

# The fake recogniser says one word per 400 ms; the gate lets this through because of figures.
AUDIO = tone(3.2, amplitude=0.52) + silence(3.0)


def start(
    tmp_path: Path, mode: str | None, recipient: str = "local", cwd: Path | None = None
) -> tuple[list[str], str]:
    """The captions that a session printed, and its status messages."""
    tmp_path.mkdir(exist_ok=True)
    config = copilot_config(tmp_path, mode or "none", recipient)
    audio = write_wav(tmp_path / "call.wav", AUDIO)
    args = ["start", "--file", str(audio), "--no-ui", *(["--copilot"] if mode else [])]
    env = {k: v for k, v in os.environ.items() if k not in ("LI_ENGINE_TOKEN", "LI_CONFIG")}
    result = subprocess.run(
        [sys.executable, "-m", "live_interpreter", "--config", str(config), *args],
        capture_output=True,
        text=True,
        env=env,
        cwd=cwd,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines(), result.stderr


def li(tmp_path: Path, *args: str) -> str:
    command = [sys.executable, "-m", "live_interpreter", "--config", str(tmp_path / "config.toml")]
    result = subprocess.run([*command, *args], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return result.stdout


def session_dir(tmp_path: Path) -> Path:
    [found] = [p for p in (tmp_path / "data" / "sessions").iterdir() if p.is_dir()]
    return found


def captions(lines: list[str]) -> list[str]:
    return [line for line in lines if line.startswith(("final", "translation"))]


def test_a_suggestion_is_shown_and_kept_with_the_session(tmp_path: Path) -> None:
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    lines, status = start(tmp_path, "ok", cwd=checkout)
    assert not list(checkout.iterdir())  # nothing of a call may end up in a repository
    assert "suggestion I can do that." in lines
    assert "stays here" in status
    directory = session_dir(tmp_path)
    [entry] = [json.loads(x) for x in (directory / "copilot.jsonl").read_text().splitlines()]
    assert entry["say"] == "I can do that."
    copilot = json.loads((directory / "metrics.json").read_text())["copilot"]
    assert copilot["requests"] >= 1 and copilot["counts"]["shown"] == 1
    assert "I can do that" not in (directory / "metrics.json").read_text()
    assert f"recap saved: {directory / 'recap.md'}" in status
    assert li(tmp_path, "recap", directory.name, "--message").startswith("Hi,\n\nThank you")
    li(tmp_path, "delete", directory.name, "--yes")
    assert not directory.exists()


@pytest.mark.parametrize("mode", ["crash", "stall"])
def test_a_broken_model_changes_nothing_in_captions_and_transcript(
    tmp_path: Path, mode: str
) -> None:
    plain, _ = start(tmp_path / "plain", None)
    lines, status = start(tmp_path / mode, mode)
    saved, no_recap = status.index("transcript saved"), status.index("no recap: ")
    assert saved < no_recap and f"li recap {session_dir(tmp_path / mode).name}" in status
    assert captions(plain) and captions(lines) == captions(plain)
    assert not any(line.startswith("suggestion") for line in lines)
    texts = []
    for name in ("plain", mode):
        journal = (session_dir(tmp_path / name) / "journal.jsonl").read_text()
        records = [json.loads(line) for line in journal.splitlines()]
        texts.append([r["text"] for r in records if "text" in r])
    assert texts[0] and texts[0] == texts[1]


def test_without_agreement_the_session_runs_and_says_why(tmp_path: Path) -> None:
    lines, status = start(tmp_path, "ok", recipient="Example Cloud")
    assert "The copilot is off" in status and "Example Cloud" in status
    assert captions(lines) and not any(line.startswith("suggestion") for line in lines)
