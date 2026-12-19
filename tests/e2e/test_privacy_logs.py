"""No session text in metrics or logs by default; a warning when the debug option is on."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from support import silence, tone, write_config, write_wav


def run_session(
    tmp_path: Path, config_text: str = ""
) -> tuple[subprocess.CompletedProcess[str], Path]:
    config = write_config(tmp_path, config_text)
    audio = write_wav(tmp_path / "speech.wav", (tone(3.2, amplitude=0.52) + silence(0.8)) * 3)
    env = {k: v for k, v in os.environ.items() if k not in ("LI_ENGINE_TOKEN", "LI_CONFIG")}
    result = subprocess.run(
        [sys.executable, "-m", "live_interpreter", "--config", str(config)]
        + ["start", "--file", str(audio), "--fast", "--no-ui"],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return result, tmp_path / "data"


def session_words(data: Path) -> set[str]:
    [directory] = (data / "sessions").iterdir()
    transcript = json.loads((directory / "transcript.json").read_text(encoding="utf-8"))
    words = set()
    for segment in transcript["segments"]:
        words |= set(re.findall(r"\w+", segment["text"]))
        words |= set(re.findall(r"\w+", segment.get("translation") or ""))
    return words


def test_default_settings_keep_session_words_out_of_metrics_and_logs(tmp_path: Path) -> None:
    result, data = run_session(tmp_path)
    words = session_words(data)
    assert len(words) >= 20  # every word of three sentences and their translations
    [directory] = (data / "sessions").iterdir()
    places = {
        "metrics.json": (directory / "metrics.json").read_text(encoding="utf-8"),
        "client log": result.stderr,
        "engine log": (data / "logs" / "engine.log").read_text(encoding="utf-8"),
    }
    for place, text in places.items():
        found = words & set(re.findall(r"\w+", text))
        assert not found, f"{place} contains session words {sorted(found)}"
    assert "debug.log_text" not in result.stderr


def test_debug_option_logs_text_after_a_warning(tmp_path: Path) -> None:
    result, data = run_session(tmp_path, "[debug]\nlog_text = true\n")
    assert "warning: debug.log_text is on" in result.stderr
    engine_log = (data / "logs" / "engine.log").read_text(encoding="utf-8")
    assert "warning: debug.log_text is on" in engine_log
    assert session_words(data) <= set(re.findall(r"\w+", engine_log))
