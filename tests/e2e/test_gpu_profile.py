"""The gpu profile on a CUDA machine with its models set up; skipped everywhere else."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from live_interpreter.eval.datasets import load_samples

pytestmark = pytest.mark.real_model


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def test_gpu_profile_prints_the_public_sample_text(tmp_path: Path) -> None:
    ctranslate2 = pytest.importorskip("ctranslate2")
    if ctranslate2.get_cuda_device_count() == 0:
        pytest.skip("no CUDA device")
    cache = Path(os.environ.get("LI_EVAL_CACHE", "eval/cache/fleurs"))
    sample = min(load_samples(cache), key=lambda sample: sample.audio.stat().st_size)
    config = tmp_path / "config.toml"
    config.write_text(
        f'[client]\ndata_dir = "{tmp_path / "data"}"\n'
        '[endpoints.local]\nmanaged = true\nprofile = "gpu"\n'
    )
    result = subprocess.run(
        [sys.executable, "-m", "live_interpreter", "--config", str(config), "start"]
        + ["--file", str(sample.audio), "--fast", "--no-ui"],
        capture_output=True,
        text=True,
        timeout=300,
        env=os.environ | {"HF_HUB_OFFLINE": "1"},
        check=True,
    )
    finals = re.findall(r"^final #\d+ \[[^]]+\] (.+)$", result.stdout, re.M)
    expected = words(sample.english)
    actual = words(" ".join(finals))
    assert len(set(expected) & set(actual)) >= 0.8 * len(set(expected)), result.stdout
