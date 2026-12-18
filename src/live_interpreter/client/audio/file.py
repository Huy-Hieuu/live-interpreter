"""Audio file input: feeds a file through the same path as live capture."""

from __future__ import annotations

import asyncio
import itertools
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import numpy as np
import soundfile
import soxr

from live_interpreter.protocol import SAMPLE_RATE

from .source import FRAME_MS, FRAME_SAMPLES, AudioError, Frame


def to_pcm(samples: np.ndarray) -> bytes:
    """Float samples in [-1, 1] to 16-bit little-endian PCM."""
    return (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()


class FileSource:
    """Decodes a file block by block, mixes it to mono and resamples it to 16 kHz.

    At real-time pace each frame is delivered when its audio would have been captured live;
    in fast mode frames are delivered as fast as they are taken. Positions come from the
    sample count, never from the clock.
    """

    def __init__(
        self,
        path: Path,
        fast: bool = False,
        name: str = "file",
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
    ) -> None:
        try:
            self.info = soundfile.info(str(path))
        except (soundfile.LibsndfileError, RuntimeError, OSError) as exc:
            raise AudioError(f"cannot read audio file {path}: {exc}") from exc
        self.path = path
        self.fast = fast
        self.name = name
        self.clock = clock
        self.sleep = sleep
        self._stopped = False

    def stop(self) -> None:
        self._stopped = True

    async def frames(self) -> AsyncIterator[Frame]:
        rate = self.info.samplerate
        resampler = None if rate == SAMPLE_RATE else soxr.ResampleStream(rate, SAMPLE_RATE, 1)
        pending = np.zeros(0, dtype=np.float32)
        index = 0
        started = self.clock()

        async def emit(samples: np.ndarray) -> Frame:
            nonlocal index
            if not self.fast:  # due when the frame's audio has fully "played"
                due = started + (index * FRAME_MS + len(samples) * 1000 / SAMPLE_RATE) / 1000
                if (wait := due - self.clock()) > 0:
                    await self.sleep(wait)
            frame = Frame(self.name, index * FRAME_MS, to_pcm(samples))
            index += 1
            return frame

        with soundfile.SoundFile(str(self.path)) as audio:
            blocks = audio.blocks(blocksize=rate, dtype="float32", always_2d=True)
            for block in itertools.chain(blocks, [None]):  # None: flush the resampler
                if block is None:
                    if resampler is None:
                        break
                    mono = resampler.resample_chunk(np.zeros(0, np.float32), last=True)
                else:
                    mono = block.mean(axis=1, dtype=np.float32)
                    if resampler is not None:
                        mono = resampler.resample_chunk(mono)
                pending = np.concatenate([pending, mono])
                while len(pending) >= FRAME_SAMPLES:
                    if self._stopped:
                        return
                    yield await emit(pending[:FRAME_SAMPLES])
                    pending = pending[FRAME_SAMPLES:]
            if len(pending) and not self._stopped:
                yield await emit(pending)
