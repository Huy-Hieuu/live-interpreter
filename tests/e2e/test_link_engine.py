"""A generated file through the file source and the link to a fake engine."""

import asyncio
import itertools
from pathlib import Path

import numpy as np
import soundfile
from support import RATE, running_engine, silence, tone

from live_interpreter.client.audio.file import FileSource
from live_interpreter.client.link import EngineLink
from live_interpreter.protocol import Final, Message, Ready, Translation

# Three sentences: the fake engine hears eight words in each 3.2 s of tone.
SENTENCES = (tone(3.2, amplitude=0.52) + silence(0.8)) * 3


def write_file(path: Path, pcm: bytes) -> Path:
    soundfile.write(str(path), np.frombuffer(pcm, dtype="<i2"), RATE, subtype="PCM_16")
    return path


def expected_sentence(first_word: int) -> str:
    return " ".join(f"n{i}" for i in range(first_word, first_word + 8)) + "."


def test_file_through_link_to_fake_engine(tmp_path: Path) -> None:
    path = write_file(tmp_path / "speech.wav", SENTENCES)

    async def session(url: str) -> list[Message]:
        link = EngineLink(url, None, itertools.count(1).__next__, fast=True)
        task = asyncio.create_task(link.run())

        async def pump() -> None:
            async for frame in FileSource(path, fast=True).frames():
                await link.put(frame)
            link.finish()

        pumping = asyncio.create_task(pump())
        events = [event async for event in link.events()]
        await asyncio.gather(task, pumping)
        return events

    with running_engine(tmp_path) as engine:
        events = asyncio.run(asyncio.wait_for(session(engine.url), 30))

    assert isinstance(events[0], Ready) and events[0].engine.profile == "fake"
    finals = [e for e in events if isinstance(e, Final)]
    translations = [e for e in events if isinstance(e, Translation)]
    texts = [expected_sentence(1), expected_sentence(9), expected_sentence(17)]
    assert [(f.seg, f.start_ms, f.end_ms, f.text) for f in finals] == [
        (1, 0, 3200, texts[0]),
        (2, 4000, 7200, texts[1]),
        (3, 8000, 11200, texts[2]),
    ]
    assert [(t.seg, t.text) for t in translations] == [
        (i + 1, t[::-1]) for i, t in enumerate(texts)
    ]
