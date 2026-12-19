"""Live capture sources with a fake capture helper and a fake input device."""

import asyncio
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest
from support import fake_helper

from live_interpreter.cli import main
from live_interpreter.client.audio import AudioError, Frame
from live_interpreter.client.audio.mic import Deliver, MicSource
from live_interpreter.client.audio.source import SessionClock
from live_interpreter.client.audio.tap import TapSource, resolve_app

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


async def collect(source: TapSource | MicSource, count: int) -> list[Frame]:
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


@pytest.mark.parametrize(
    ("name", "found"),
    [
        ("zoom.us", ("us.zoom.xos", "zoom.us")),
        ("Google Chrome", ("com.google.Chrome", "Google Chrome")),
        ("us.zoom.xos", ("us.zoom.xos", "zoom.us")),
        ("zoom", ("us.zoom.xos", "zoom.us")),
    ],
)
def test_application_names_resolve(tmp_path: Path, name: str, found: tuple[str, str]) -> None:
    assert resolve_app(fake_helper(tmp_path), name) == found


def test_application_not_running_or_ambiguous(tmp_path: Path) -> None:
    helper = fake_helper(tmp_path)
    with pytest.raises(AudioError, match="'Safari' is not running"):
        resolve_app(helper, "Safari")
    with pytest.raises(AudioError, match="several applications"):
        resolve_app(helper, "chrome")


def test_application_source_taps_the_bundle(tmp_path: Path) -> None:
    helper = fake_helper(tmp_path, "play(1)\n")
    source = TapSource(helper, SessionClock(), print, app=("us.zoom.xos", "zoom.us"))
    frames = asyncio.run(collect(source, 2))
    assert (tmp_path / "args").read_text() == "--app us.zoom.xos"
    assert {frame.source for frame in frames} == {"app"}


def test_li_apps_lists_running_applications(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LI_AUDIOTAP", str(fake_helper(tmp_path)))
    assert main(["apps"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Google Chrome\tcom.google.Chrome",
        "Google Chrome Beta\tcom.google.Chrome.beta",
        "zoom.us\tus.zoom.xos",
    ]


@contextmanager
def fake_device(deliver: Deliver) -> Generator[None]:
    """An input device that delivers 100 ms blocks in real time."""
    running = threading.Event()
    running.set()

    def produce() -> None:
        while running.is_set():
            deliver(b"\x20\x00" * 1600)
            time.sleep(0.1)

    thread = threading.Thread(target=produce, daemon=True)
    thread.start()
    try:
        yield
    finally:
        running.clear()
        thread.join()


def test_system_and_microphone_share_the_session_timeline(tmp_path: Path) -> None:
    timeline = SessionClock()
    tap = TapSource(fake_helper(tmp_path, "play(5)\n"), timeline, print)
    mic = MicSource(timeline, open_input=fake_device)

    async def scenario() -> tuple[list[Frame], list[Frame]]:
        system = asyncio.create_task(collect(tap, 20))
        await asyncio.sleep(1)  # the user starts speaking one second later
        spoken = asyncio.create_task(collect(mic, 5))
        return await system, await spoken

    system, spoken = asyncio.run(asyncio.wait_for(scenario(), 10))
    assert system[0].position_ms == 0
    assert abs(spoken[0].position_ms - 1000) <= 200
    assert [f.position_ms - spoken[0].position_ms for f in spoken] == [0, 100, 200, 300, 400]
    assert {f.source for f in spoken} == {"mic"}


def test_audio_library_is_not_loaded_when_the_microphone_is_off(tmp_path: Path) -> None:
    helper = fake_helper(tmp_path)
    code = textwrap.dedent(
        f"""\
        import os, sys
        os.environ["LI_AUDIOTAP"] = {str(helper)!r}
        from live_interpreter.client.headless import live_sources
        from live_interpreter.config import load_config
        if sys.platform == "darwin":
            live_sources(load_config(None), print)
        assert "sounddevice" not in sys.modules, "sounddevice was imported"
        """
    )
    config = tmp_path / "config.toml"
    config.write_text(f'[client]\ndata_dir = "{tmp_path}"\n')
    env = {"LI_CONFIG": str(config), "PATH": "/usr/bin:/bin"}
    subprocess.run([sys.executable, "-c", code], check=True, env=env, timeout=30)
