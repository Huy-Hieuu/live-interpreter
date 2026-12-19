"""Live capture sources with a fake capture helper and a fake input device."""

import asyncio
from pathlib import Path

import pytest
from support import fake_helper

from live_interpreter.client.audio import AudioError, Frame
from live_interpreter.client.audio.source import SessionClock
from live_interpreter.client.audio.tap import TapSource

CRASH_ONCE = """\
play(0.5)
if run == 0:
    print("error: crashed", file=sys.stderr)
    sys.exit(1)
play(5)
"""
DENIED = """\
print("error permission: system audio recording is not allowed", file=sys.stderr)
sys.exit(2)
"""


async def collect(source: TapSource, count: int) -> list[Frame]:
    frames: list[Frame] = []
    async for frame in source.frames():
        frames.append(frame)
        if len(frames) == count:
            source.stop()
    return frames


def test_restarts_the_helper_and_continues_the_timeline(tmp_path: Path) -> None:
    helper = fake_helper(tmp_path, CRASH_ONCE)
    statuses: list[str] = []
    source = TapSource(helper, SessionClock(), statuses.append)
    frames = asyncio.run(asyncio.wait_for(collect(source, 10), 10))
    positions = [frame.position_ms for frame in frames]
    assert positions[:5] == [0, 100, 200, 300, 400]
    # the second run starts on the session clock, after the lost time and within 3 s
    assert 500 < positions[5] < 500 + 3000
    assert positions[5:] == [positions[5] + 100 * i for i in range(5)]
    assert {frame.source for frame in frames} == {"system"}
    assert statuses == ["system: capture stopped (error: crashed); restarting"]


def test_permission_error_names_the_setting(tmp_path: Path) -> None:
    source = TapSource(fake_helper(tmp_path, DENIED), SessionClock(), print)
    with pytest.raises(AudioError, match="Screen & System Audio Recording"):
        asyncio.run(collect(source, 1))


def test_helper_that_keeps_failing_ends_the_source(tmp_path: Path) -> None:
    body = 'print("error: no output device", file=sys.stderr)\nsys.exit(1)\n'
    source = TapSource(fake_helper(tmp_path, body), SessionClock(), print, restart_delay_s=0)
    with pytest.raises(AudioError, match="keeps stopping: error: no output device"):
        asyncio.run(collect(source, 1))
    assert (tmp_path / "runs").read_text() == "3"


def test_digital_silence_warns_once(tmp_path: Path) -> None:
    statuses: list[str] = []
    helper = fake_helper(tmp_path, 'play(1, b"\\x00\\x00")\n')
    source = TapSource(helper, SessionClock(), statuses.append, silence_s=0.3)
    asyncio.run(collect(source, 8))
    (warning,) = statuses
    assert warning.startswith("system: no audio received for 0.3 s")
    assert "System Audio Recording" in warning


def test_sound_before_the_limit_prevents_the_warning(tmp_path: Path) -> None:
    statuses: list[str] = []
    helper = fake_helper(tmp_path, 'play(0.1)\nplay(1, b"\\x00\\x00")\n')
    source = TapSource(helper, SessionClock(), statuses.append, silence_s=0.3)
    asyncio.run(collect(source, 8))
    assert statuses == []
