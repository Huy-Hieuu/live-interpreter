"""Makes tests/support.py importable from every test directory, and keeps tests away from the
real capture helper (it would record this machine's audio)."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def no_real_capture(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not request.node.get_closest_marker("real_capture"):
        monkeypatch.setenv("LI_AUDIOTAP", str(tmp_path / "no-audiotap"))
