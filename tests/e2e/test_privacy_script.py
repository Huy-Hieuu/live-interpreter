"""scripts/check_privacy.py with a managed fake engine: destinations and audio files."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from support import copilot_config, silence, tone, write_config, write_wav

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_privacy.py"


def check(*args: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in ("LI_ENGINE_TOKEN", "LI_CONFIG")}
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, env=env, timeout=60
    )


def test_a_local_session_talks_only_to_loopback_and_writes_no_audio(tmp_path: Path) -> None:
    audio = write_wav(tmp_path / "public.wav", tone(2.4, amplitude=0.52) + silence(0.6))
    config = write_config(tmp_path)
    result = check(
        "session", "--file", str(audio), "--config", str(config), "--root", str(tmp_path)
    )
    lines = result.stdout.splitlines()
    assert result.returncode == 0, result.stdout
    assert "pass  the session completed" in lines
    assert any(line.startswith("pass  destination 127.0.0.1:") for line in lines), lines
    assert "pass  no audio file was created" in lines


@pytest.mark.parametrize("mode", ["ok", "leak"])
def test_a_copilot_model_on_this_mac_must_not_contact_anything_else(
    tmp_path: Path, mode: str
) -> None:
    audio = write_wav(tmp_path / "public.wav", tone(3.2, amplitude=0.52) + silence(3.0))
    config = copilot_config(tmp_path, mode, text="enabled = true\n")
    result = check(
        "session", "--file", str(audio), "--config", str(config), "--root", str(tmp_path)
    )
    foreign = "FAIL  destination 192.0.2.1:9" in result.stdout.splitlines()
    assert (result.returncode, foreign) == ((1, True) if mode == "leak" else (0, False)), result
    assert "pass  the session completed" in result.stdout


def test_audio_files_are_found_by_name_and_by_content(tmp_path: Path) -> None:
    since = time.time() - 1
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "capture.WAV").write_bytes(b"\0" * 8)
    (tmp_path / "blob.bin").write_bytes(b"RIFF\0\0\0\0WAVE")
    (tmp_path / "notes.txt").write_text("no audio here")
    os.mkfifo(tmp_path / "pipe")  # reading it would block
    result = check("find-audio", "--since", str(since), "--root", str(tmp_path))
    assert result.returncode == 1
    found = sorted(line.rsplit(": ", 1)[1] for line in result.stdout.splitlines())
    assert found == [str(tmp_path / "blob.bin"), str(tmp_path / "nested" / "capture.WAV")]
    later = check("find-audio", "--since", str(time.time() + 60), "--root", str(tmp_path))
    assert later.returncode == 0 and "pass  no audio file was created" in later.stdout
