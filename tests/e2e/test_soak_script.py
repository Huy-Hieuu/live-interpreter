"""scripts/soak.py, briefly, with tones and a managed fake engine."""

import json
import os
import subprocess
import sys
from pathlib import Path

from support import write_config

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "soak.py"


def test_short_soak_reports_latency_memory_and_the_journal(tmp_path: Path) -> None:
    env = {k: v for k, v in os.environ.items() if k not in ("LI_ENGINE_TOKEN", "LI_CONFIG")}
    out = tmp_path / "soak.json"
    config = write_config(tmp_path)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--minutes", "0.25", "--tones", "--config", str(config)]
        + ["--out", str(out)],
        capture_output=True,
        text=True,
        env=env,
        timeout=90,
    )
    assert "pass  journal exports" in result.stdout.splitlines(), result.stdout + result.stderr
    report = json.loads(out.read_text())
    assert report["profile"] == "fake" and report["states"] == [
        "starting",
        "live on local",
        "stopped",
    ]
    assert report["final_ms_first"]["count"] >= 1
    # both processes were sampled: this one and the managed engine
    assert all(client and engine for _, client, engine in report["memory_kb"][3:])
    assert not (tmp_path / "data" / "sessions").exists()  # a temporary data directory
