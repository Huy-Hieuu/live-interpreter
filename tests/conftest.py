"""Makes tests/support.py importable from every test directory, keeps tests away from the
real capture helper (it would record this machine's audio) and keeps Qt windows offscreen."""

import os
from pathlib import Path

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # also for `li` commands the tests start


@pytest.fixture(autouse=True)
def no_real_capture(
    request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not request.node.get_closest_marker("real_capture"):
        monkeypatch.setenv("LI_AUDIOTAP", str(tmp_path / "no-audiotap"))
