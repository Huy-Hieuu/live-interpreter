"""scripts/gpu_up.sh and gpu_down.sh with the fake profile and without the LLM server."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from support import free_port, get_health, write_config

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(shutil.which("curl") is None, reason="needs curl")


def script(name: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(ROOT / "scripts" / name)], capture_output=True, text=True, env=env, timeout=120
    )


def test_engine_starts_on_loopback_with_a_token_and_stops(tmp_path: Path) -> None:
    port = free_port()
    run_dir = tmp_path / "run"
    env = os.environ | {
        "LI_CONFIG": str(write_config(tmp_path)),
        "LI_PROFILE": "fake",
        "LI_START_LLM": "0",
        "LI_ENGINE_PORT": str(port),
        "LI_RUN_DIR": str(run_dir),
        "LI_BIN": str(Path(sys.executable).with_name("li")),
        "LI_ENGINE_TOKEN": "test-token",
    }
    no_token = script("gpu_up.sh", {k: v for k, v in env.items() if k != "LI_ENGINE_TOKEN"})
    assert no_token.returncode == 1 and "set LI_ENGINE_TOKEN" in no_token.stderr

    try:
        up = script("gpu_up.sh", env)
        assert up.returncode == 0, up.stderr
        assert f"ssh -N -L 9443:127.0.0.1:{port}" in up.stdout
        health = get_health(f"ws://127.0.0.1:{port}")
        assert health is not None and health["state"] == "ready"
        pid = (run_dir / "engine.pid").read_text().strip()
        again = script("gpu_up.sh", env)  # idempotent: the running engine is kept
        assert again.returncode == 0 and "already running" in again.stdout
        assert (run_dir / "engine.pid").read_text().strip() == pid
        if shutil.which("lsof"):
            listening = subprocess.run(
                ["lsof", "-nP", "-a", "-p", pid, "-iTCP", "-sTCP:LISTEN"],
                capture_output=True,
                text=True,
            ).stdout
            assert f"127.0.0.1:{port}" in listening and "*:" not in listening
    finally:
        down = script("gpu_down.sh", env)
    assert down.returncode == 0 and "stopped engine" in down.stdout
    assert get_health(f"ws://127.0.0.1:{port}") is None
    assert not (run_dir / "engine.pid").exists()


FAKE_VLLM = """#!{python}
# A stand-in for `vllm serve <model> --host <host> --port <port> ...`: lists the model.
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer

args = sys.argv[1:]
model, port = args[1], int(args[args.index("--port") + 1])
assert args[args.index("--host") + 1] == "127.0.0.1"

class Models(BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({{"data": [{{"id": model}}]}}).encode()
        self.send_response(200)
        self.end_headers()
        self.wfile.write(body)

HTTPServer(("127.0.0.1", port), Models).serve_forever()
"""


def test_llm_server_starts_first_and_stops_last(tmp_path: Path) -> None:
    vllm = tmp_path / "vllm"
    vllm.write_text(FAKE_VLLM.format(python=sys.executable))
    vllm.chmod(0o755)
    llm_port, port = free_port(), free_port()
    run_dir = tmp_path / "run"
    env = os.environ | {
        "LI_CONFIG": str(write_config(tmp_path)),
        "LI_PROFILE": "fake",
        "LI_VLLM": str(vllm),
        "LI_LLM_PORT": str(llm_port),
        "LI_ENGINE_PORT": str(port),
        "LI_RUN_DIR": str(run_dir),
        "LI_BIN": str(Path(sys.executable).with_name("li")),
        "LI_ENGINE_TOKEN": "test-token",
    }
    try:
        up = script("gpu_up.sh", env)
        assert up.returncode == 0, up.stderr
        assert up.stdout.index("the LLM server") < up.stdout.index("the engine")
        assert (run_dir / "llm.pid").is_file()
    finally:
        down = script("gpu_down.sh", env)
    assert down.stdout.splitlines() == ["gpu_down: stopped engine", "gpu_down: stopped llm"]
    assert not (run_dir / "llm.pid").exists()
