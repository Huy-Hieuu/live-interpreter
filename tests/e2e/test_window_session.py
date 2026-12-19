"""`li start --file <path>` with the caption window, offscreen."""

import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from support import silence, tone, write_config, write_wav

pytest.importorskip("PySide6")


def test_window_session_saves_the_transcript_and_the_window_settings(tmp_path: Path) -> None:
    config = write_config(tmp_path)
    audio = write_wav(tmp_path / "speech.wav", (tone(3.2, amplitude=0.52) + silence(0.8)) * 2)
    env = {k: v for k, v in os.environ.items() if k not in ("LI_ENGINE_TOKEN", "LI_CONFIG")}
    result = subprocess.run(
        [sys.executable, "-m", "live_interpreter", "--config", str(config)]
        + ["start", "--file", str(audio), "--fast", "--title", "Window"],
        capture_output=True,
        text=True,
        env=env | {"QT_QPA_PLATFORM": "offscreen"},
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""  # captions go to the window, not the terminal
    assert "li: live on local\n" in result.stderr and "transcript saved: " in result.stderr
    [directory] = (tmp_path / "data" / "sessions").iterdir()
    data = json.loads((directory / "transcript.json").read_text(encoding="utf-8"))
    assert data["session"]["title"] == "Window" and len(data["segments"]) == 2
    metrics = json.loads((directory / "metrics.json").read_text(encoding="utf-8"))
    assert set(metrics) == {
        "latency_ms",
        "translations",
        "failovers",
        "reconnects",
        "gaps",
        "dropped_audio_ms",
        "engines",
    }
    assert set(metrics["latency_ms"]) == {"first_partial", "final", "translation", "caption_shown"}
    assert metrics["latency_ms"]["caption_shown"]["count"] == 2
    assert metrics["translations"] == {"done": 2, "failed": 0}
    assert metrics["engines"][0]["endpoint"] == "local"
    settings = json.loads((tmp_path / "data" / "captions.json").read_text(encoding="utf-8"))
    assert settings["font_size"] == 24 and len(settings["geometry"]) == 4


@pytest.mark.skipif(
    sys.platform != "darwin",
    reason="the menu bar app is macOS-only; headless Linux has no system tray to run it in",
)
def test_menu_bar_app_starts_and_quits_on_interrupt(tmp_path: Path) -> None:
    config = write_config(tmp_path)
    proc = subprocess.Popen(
        [sys.executable, "-m", "live_interpreter", "--config", str(config), "app"],
        stderr=subprocess.PIPE,
        text=True,
        env=os.environ | {"QT_QPA_PLATFORM": "offscreen", "PYTHONFAULTHANDLER": "1"},
    )
    try:
        assert proc.stderr is not None
        for line in proc.stderr:  # after any notices from Qt
            if "running in the menu bar" in line:
                break
        proc.send_signal(signal.SIGINT)
        try:
            _, rest = proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            proc.send_signal(signal.SIGABRT)  # the fault handler prints where it hangs
            _, rest = proc.communicate(timeout=10)
        assert proc.returncode == 0, rest
    finally:
        proc.kill()
