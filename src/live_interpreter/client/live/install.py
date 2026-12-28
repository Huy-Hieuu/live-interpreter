"""Builds, installs and opens the app of `native/app`."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from live_interpreter.config import default_data_dir

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / "native" / "app"
NAME = "Trợ lý cuộc gọi.app"
SETUP = "app.json"


class AppError(Exception):
    """The app cannot be built or opened; the message says why."""


def setup(config: Path | None) -> dict[str, object]:
    """What the app reads when it opens. It names this copy of the project, so an update of the
    project needs no new app, and macOS keeps the permissions that the app was given."""
    own = ["--config", str(config.resolve())] if config else []
    page = Path(__file__).parent / "page" / "index.html"
    return {
        "brain": [str(Path(sys.executable)), "-m", "live_interpreter", *own, "brain"],
        "page": str(page),
    }


def _built() -> Path:
    try:
        done = subprocess.run([str(SOURCE / "build.sh")], capture_output=True, text=True)
    except OSError as exc:
        raise AppError(f"cannot run {SOURCE / 'build.sh'}: {exc.strerror}") from exc
    if done.returncode:
        raise AppError(f"the app cannot be built:\n{done.stdout[-2000:]}{done.stderr[-2000:]}")
    return SOURCE / ".build" / NAME


def _newest(folder: Path) -> float:
    files = [folder / "Info.plist", *(folder / "Sources").glob("*.swift")]
    return max(file.stat().st_mtime for file in files)


def install(config: Path | None, target: Path | None = None) -> Path:
    """The app in the Applications folder of the user, built again only when its source is
    newer."""
    if sys.platform != "darwin":
        raise AppError("the app needs macOS 26 or newer")
    app = (target or Path.home() / "Applications") / NAME
    binary = app / "Contents" / "MacOS" / "LiveInterpreter"
    if not binary.is_file() or binary.stat().st_mtime < _newest(SOURCE):
        print("Building the app, about a minute the first time.", file=sys.stderr)
        built = _built()
        app.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(app, ignore_errors=True)
        shutil.copytree(built, app, copy_function=shutil.copy)
        os.utime(binary)
    folder = default_data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / SETUP).write_text(json.dumps(setup(config), indent=2) + "\n", encoding="utf-8")
    return app


def run(config: Path | None, notes: str | None) -> int:
    app = install(config)
    start = ["--args", "--start", notes] if notes is not None else []
    return subprocess.run(["open", str(app), *start]).returncode
