"""A session whose microphone fails: captions of the other side go on, and the user knows."""

import asyncio
import json
from pathlib import Path

from support import fake_helper, write_config

from live_interpreter.client.audio.mic import NO_SIGNAL, MicSource, MicState
from live_interpreter.client.audio.source import SessionClock
from live_interpreter.client.audio.tap import TapSource
from live_interpreter.client.session import Session
from live_interpreter.config import load_config

BODY = """\
if args == ["--mic"]:
    play(0.5)
    print("error permission: the microphone is not allowed", file=sys.stderr)
    sys.exit(2)
play(4, b"\\x8f\\x42")  # the fake engine hears words at this loudness
play(8, b"\\x00\\x00")
"""


def test_a_failing_microphone_does_not_end_the_captions(tmp_path: Path) -> None:
    helper = fake_helper(tmp_path, BODY)
    config = write_config(tmp_path)
    timeline = SessionClock()
    said: list[str] = []
    states: list[MicState] = []
    tap = TapSource(helper, timeline, said.append)
    session = Session(
        load_config(config),
        config,
        [tap, MicSource(helper, timeline, said.append)],
        [],
        on_microphone=states.append,
    )

    async def scenario() -> None:
        running = asyncio.create_task(session.run())
        while NO_SIGNAL not in states:
            await asyncio.sleep(0.1)
        session.stop()
        await running

    asyncio.run(asyncio.wait_for(scenario(), 60))
    assert len(said) == 1 and "Microphone" in said[0]
    markdown = session.finish()
    assert markdown is not None
    metrics = json.loads((markdown.parent / "metrics.json").read_text())
    assert metrics["latency_ms"]["final"]["count"] >= 1
