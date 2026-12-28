"""Runs the commands of the user guide and the README quick start that need no hardware,
with the fake engine profile; every other command must be one known to need hardware."""

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

from support import silence, tone, write_config, write_wav

ROOT = Path(__file__).resolve().parents[2]
# Commands that need models, the capture helper, a GPU or a person at the Mac.
NEEDS_HARDWARE = {"setup", "doctor", "app", "apps", "start", "open", "copilot", "recap"}
RUNS = {"context", "start --file", "sessions", "show", "rename", "export", "delete", "config"}


def li_commands(doc: Path) -> list[list[str]]:
    blocks = re.findall(r"```bash\n(.*?)```", doc.read_text(encoding="utf-8"), re.DOTALL)
    lines = [line.split("  #")[0] for block in blocks for line in block.splitlines()]
    return [shlex.split(line)[3:] for line in lines if line.startswith("uv run li ")]


def kind(args: list[str]) -> str:
    return "start --file" if args[:2] == ["start", "--file"] else args[0]


def test_documented_commands_run_on_the_fake_engine(tmp_path: Path) -> None:
    guide = li_commands(ROOT / "docs" / "user-guide.md")
    quick_start = li_commands(ROOT / "README.md")
    for args in guide + quick_start:
        assert kind(args) in RUNS | NEEDS_HARDWARE, f"unclassified documented command {args}"
    runnable = [args for args in guide if kind(args) in RUNS]
    assert [kind(args) for args in runnable] == [
        "context",
        "context",
        "start --file",
        "sessions",
        "show",
        "rename",
        "export",
        "delete",
        "config",
    ]

    config = write_config(tmp_path)
    talk = write_wav(tmp_path / "talk.wav", tone(3.2, amplitude=0.52) + silence(0.8))
    env = {k: v for k, v in os.environ.items() if k not in ("LI_ENGINE_TOKEN", "LI_CONFIG")}
    session_id = ""
    for args in runnable:
        args = [str(talk) if a == "talk.wav" else a.replace("<id>", session_id) for a in args]
        result = subprocess.run(
            [sys.executable, "-m", "live_interpreter", "--config", str(config), *args],
            capture_output=True,
            text=True,
            env=env,
            stdin=subprocess.DEVNULL,
            timeout=60,
        )
        assert result.returncode == 0, f"{args}: {result.stderr}"
        if args[0] == "sessions":
            session_id = result.stdout.split()[0]
        if args[0] == "show":
            assert "n1" in result.stdout  # the fake engine's first word
