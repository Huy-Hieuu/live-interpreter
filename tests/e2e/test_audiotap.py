"""The capture helper against real system audio. It plays a public sample out loud and
needs the system audio permission, so it runs by hand: pytest -m real_capture."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest

from live_interpreter.eval.datasets import load_samples

HELPER = Path(__file__).parents[2] / "native/audiotap/.build/release/audiotap"
pytestmark = [
    pytest.mark.real_capture,
    pytest.mark.skipif(sys.platform != "darwin", reason="Core Audio taps need macOS"),
]


def output_state() -> tuple[str, str]:
    """The default output device and its volume."""
    profile = subprocess.run(
        ["system_profiler", "-json", "SPAudioDataType"], capture_output=True, check=True
    )
    devices = json.loads(profile.stdout)["SPAudioDataType"][0]["_items"]
    default = next(d["_name"] for d in devices if d.get("coreaudio_default_audio_output_device"))
    volume = subprocess.run(
        ["osascript", "-e", "output volume of (get volume settings)"],
        capture_output=True,
        text=True,
        check=True,
    )
    return default, volume.stdout.strip()


def test_helper_captures_what_plays() -> None:
    assert HELPER.is_file(), "build the helper with native/audiotap/build.sh"
    cache = Path(os.environ.get("LI_EVAL_CACHE", "eval/cache/fleurs"))
    sample = min(load_samples(cache), key=lambda sample: sample.audio.stat().st_size)
    before = output_state()
    tap = subprocess.Popen([HELPER], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        time.sleep(1)  # noise floor before the sample
        subprocess.run(["afplay", str(sample.audio)], check=True, timeout=60)
    finally:
        tap.send_signal(signal.SIGTERM)
    out, err = tap.communicate(timeout=10)
    assert tap.returncode == 0, err.decode()
    assert err.decode().startswith("started")
    pcm = np.frombuffer(out, dtype=np.int16).astype(np.float64)
    windows = pcm[: len(pcm) // 1600 * 1600].reshape(-1, 1600)
    rms = np.sqrt((windows**2).mean(axis=1))
    floor = np.median(rms[:8]) + 1  # the first 0.8 s are before the sample starts
    assert (rms > 10 * floor).sum() >= 10, "no signal above the noise floor"
    assert output_state() == before
