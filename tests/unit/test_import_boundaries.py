import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_import_boundaries.py"


def package(root: Path, modules: dict[str, str]) -> Path:
    """Build a live_interpreter package tree; every directory gets an __init__.py."""
    package_dir = root / "live_interpreter"
    for name, source in {"__init__.py": "__version__ = '0'\n", **modules}.items():
        path = package_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        for parent in path.relative_to(package_dir).parents:
            (package_dir / parent / "__init__.py").touch()
        path.write_text(source)
    return package_dir


def run_check(package_dir: Path | None = None) -> subprocess.CompletedProcess[str]:
    args = [sys.executable, str(SCRIPT)] + ([str(package_dir)] if package_dir else [])
    return subprocess.run(args, capture_output=True, text=True)


ALLOWED = {
    "protocol/messages.py": "import json\nfrom . import version\n",
    "protocol/version.py": "",
    "config.py": "import tomllib\n",
    "engine/server.py": "from live_interpreter import __version__, config\n"
    "from live_interpreter.protocol import messages\nfrom . import models\n",
    "engine/ports.py": "",
    "engine/models.py": "from .adapters import fake\n",
    "engine/adapters/fake.py": "from live_interpreter.engine.ports import Transcriber\n",
    "client/link.py": "from ..protocol import messages\n",
    "client/transcript/journal.py": "from .model import Record\n",
    "client/transcript/model.py": "",
    "client/ui/captions_window.py": "from PySide6 import QtWidgets\n",
    "client/ui/menu.py": "import PySide6.QtGui\n",
    "cli.py": "from live_interpreter.client import link\n"
    "from live_interpreter.engine import server\n",
}


def test_allowed_tree_passes(tmp_path: Path) -> None:
    result = run_check(package(tmp_path, ALLOWED))
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("module", "source", "message"),
    [
        ("client/session.py", "from live_interpreter.engine import server\n", "client imports"),
        ("client/session.py", "from ..engine import server\n", "client imports"),
        ("client/session.py", "from live_interpreter import engine\n", "client imports"),
        ("engine/stream.py", "import live_interpreter.client.link\n", "engine imports"),
        ("protocol/messages.py", "from live_interpreter import __version__\n", "protocol"),
        ("protocol/messages.py", "from live_interpreter.config import Config\n", "protocol"),
        ("engine/stream.py", "from .adapters import fake\n", "only engine.models imports"),
        ("engine/adapters/fake.py", "from ..pipeline import segmenter\n", "adapters import"),
        ("client/transcript/journal.py", "from ..audio import file\n", "transcript knows"),
        ("client/ui/captions_model.py", "from PySide6 import QtCore\n", "only client/ui windows"),
        ("client/session.py", "import PySide6\n", "only client/ui windows"),
    ],
)
def test_forbidden_import_fails(tmp_path: Path, module: str, source: str, message: str) -> None:
    result = run_check(package(tmp_path, {**ALLOWED, module: source}))
    assert result.returncode == 1
    assert f"live_interpreter/{module}: imports" in result.stderr
    assert message in result.stderr


def test_real_tree_passes() -> None:
    result = run_check()
    assert result.returncode == 0, result.stderr
