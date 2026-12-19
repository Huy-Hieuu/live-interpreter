"""`li start --file <path> --no-ui` with a managed fake engine."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from support import free_port, silence, tone, write_config, write_wav

SENTENCES = (tone(3.2, amplitude=0.52) + silence(0.8)) * 3


def li(config: Path, *args: str, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k not in ("LI_ENGINE_TOKEN", "LI_CONFIG")}
    return subprocess.run(
        [sys.executable, "-m", "live_interpreter", "--config", str(config), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
    )


def managed_engines(config: Path) -> list[str]:
    ps = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
    return [line for line in ps.splitlines() if "--managed" in line and str(config) in line]


def sentence(first_word: int) -> str:
    return " ".join(f"n{i}" for i in range(first_word, first_word + 8)) + "."


def test_headless_fast_run_prints_captions(tmp_path: Path) -> None:
    config = write_config(tmp_path)
    audio = write_wav(tmp_path / "speech.wav", SENTENCES)
    result = li(config, "start", "--file", str(audio), "--no-ui", "--fast")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    finals = [line for line in lines if line.startswith("final ")]
    translations = [line for line in lines if line.startswith("translation ")]
    assert finals == [
        f"final #1 [file 00:00:00] {sentence(1)}",
        f"final #2 [file 00:00:04] {sentence(9)}",
        f"final #3 [file 00:00:08] {sentence(17)}",
    ]
    assert translations == [
        f"translation #{i} [file] {sentence(first)[::-1]}" for i, first in ((1, 1), (2, 9), (3, 17))
    ]
    assert lines[0].startswith("partial #1 [file 00:00:00] n1")
    assert lines.index(finals[0]) < lines.index(translations[0])
    assert "li: live on local\n" in result.stderr
    assert managed_engines(config) == []


def test_real_time_run_lasts_as_long_as_the_file(tmp_path: Path) -> None:
    config = write_config(tmp_path)
    audio = write_wav(tmp_path / "short.wav", tone(2.4, amplitude=0.52) + silence(0.6))
    started = time.monotonic()
    result = li(config, "start", "--file", str(audio), "--no-ui")
    assert result.returncode == 0, result.stderr
    assert time.monotonic() - started >= 3.0
    # no sentence end: the open segment is finalised when the file ends
    assert "final #1 [file 00:00:00] n1 n2 n3 n4 n5 n6" in result.stdout.splitlines()
    assert managed_engines(config) == []


def test_unsupported_start_options_are_explained(tmp_path: Path) -> None:
    config = write_config(tmp_path)
    no_helper = li(config, "start", "--no-ui")
    expected = "native/audiotap/build.sh" if sys.platform == "darwin" else "macOS"
    assert no_helper.returncode == 2 and expected in no_helper.stderr
    missing = li(config, "start", "--no-ui", "--file", str(tmp_path / "missing.wav"))
    assert missing.returncode == 2 and "missing.wav" in missing.stderr


def test_dead_first_endpoint_falls_back_to_the_second(tmp_path: Path) -> None:
    dead = f"ws://127.0.0.1:{free_port()}"
    config = write_config(
        tmp_path, f'[endpoints.gpu]\nurl = "{dead}"\n', 'endpoints = ["gpu", "local"]\n'
    )
    audio = write_wav(tmp_path / "speech.wav", SENTENCES)
    result = li(config, "start", "--file", str(audio), "--no-ui", "--fast")
    assert result.returncode == 0, result.stderr
    assert "li: live on local (fallback)\n" in result.stderr
    (folder,) = (tmp_path / "data" / "sessions").iterdir()
    markdown = (folder / "transcript.md").read_text()
    assert "- Engines: local (profile fake, asr fake, mt fake) from 00:00:00" in markdown
    engines = json.loads((folder / "transcript.json").read_text())["session"]["engines"]
    assert [(e["endpoint"], e["profile"], e["from_ms"]) for e in engines] == [("local", "fake", 0)]
