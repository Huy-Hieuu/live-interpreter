"""The microphone as the `mic` source; the audio library is loaded only when it is on."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from typing import Any

from live_interpreter.protocol import SAMPLE_RATE

from .source import FRAME_SAMPLES, AudioError, Chunker, Frame, SessionClock
from .tap import permission_help

Deliver = Callable[[bytes], None]
OpenInput = Callable[[Deliver], AbstractContextManager[object]]


@contextmanager
def default_input(deliver: Deliver) -> Generator[None]:
    """The default input device as 16 kHz mono 16-bit PCM; macOS converts the rate."""
    import sounddevice  # first use of the audio library: only when the microphone is on

    def callback(data: Any, frames: int, time: Any, status: Any) -> None:
        deliver(bytes(data))

    try:
        stream = sounddevice.RawInputStream(
            samplerate=SAMPLE_RATE,
            channels=1,
            dtype="int16",
            blocksize=FRAME_SAMPLES,
            callback=callback,
        )
    except sounddevice.PortAudioError as exc:
        fix = permission_help("microphone")
        raise AudioError(f"cannot open the microphone ({exc}); {fix}") from exc
    with stream:
        yield


class MicSource:
    name = "mic"

    def __init__(self, timeline: SessionClock, open_input: OpenInput = default_input) -> None:
        self.timeline = timeline
        self.open_input = open_input
        self._queue: asyncio.Queue[bytes | None] = asyncio.Queue()
        self._stopped = False

    def stop(self) -> None:
        self._stopped = True
        self._queue.put_nowait(None)

    async def frames(self) -> AsyncIterator[Frame]:
        loop = asyncio.get_running_loop()

        def deliver(pcm: bytes) -> None:  # on the audio thread
            loop.call_soon_threadsafe(self._queue.put_nowait, pcm)

        if self._stopped:
            return
        with self.open_input(deliver):
            chunker = Chunker(self.name, self.timeline.now_ms())
            while (pcm := await self._queue.get()) is not None:
                for frame in chunker.add(pcm):
                    yield frame
