import asyncio
import itertools
from pathlib import Path

import numpy as np
import pytest
import soundfile

from live_interpreter.client.audio import AudioError, Frame
from live_interpreter.client.audio.file import FileSource


def write_wav(path: Path, left: np.ndarray, right: np.ndarray, rate: int) -> Path:
    soundfile.write(str(path), np.stack([left, right], axis=1), rate, subtype="PCM_16")
    return path


def sine(seconds: float, rate: int, freq: float = 1000.0, amplitude: float = 0.5) -> np.ndarray:
    t = np.arange(round(seconds * rate)) / rate
    return np.sin(2 * np.pi * freq * t) * amplitude


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps = 0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps += 1
        self.now += seconds


def collect(source: FileSource, clock: FakeClock | None = None) -> list[tuple[float, Frame]]:
    async def run() -> list[tuple[float, Frame]]:
        return [(clock() if clock else 0.0, frame) async for frame in source.frames()]

    return asyncio.run(run())


def samples(frames: list[Frame]) -> np.ndarray:
    return np.frombuffer(b"".join(f.pcm for f in frames), dtype="<i2").astype(np.float64) / 32767


def test_48k_stereo_becomes_16k_mono_frames(tmp_path: Path) -> None:
    tone = sine(3.05, 48000, amplitude=0.6)
    path = write_wav(tmp_path / "a.wav", tone, np.zeros_like(tone), 48000)
    frames = [f for _, f in collect(FileSource(path, fast=True))]

    assert [f.position_ms for f in frames] == [i * 100 for i in range(len(frames))]
    assert all(len(f.pcm) == 3200 for f in frames[:-1])  # 100 ms of 16-bit samples at 16 kHz
    assert all(f.source == "file" for f in frames)
    audio = samples(frames)
    assert abs(len(audio) - 3.05 * 16000) <= 160
    middle = audio[8000:40000]
    # left at 0.6 and a silent right channel mix to 0.3: RMS of a sine is amplitude / sqrt(2)
    assert np.sqrt(np.mean(middle**2)) == pytest.approx(0.3 / np.sqrt(2), rel=0.02)
    spectrum = np.abs(np.fft.rfft(middle))
    assert np.argmax(spectrum) * 16000 / len(middle) == pytest.approx(1000, abs=2)


def test_opposite_channels_mix_to_silence(tmp_path: Path) -> None:
    tone = sine(1.0, 44100)
    path = write_wav(tmp_path / "b.wav", tone, -tone, 44100)
    audio = samples([f for _, f in collect(FileSource(path, fast=True))])
    assert np.max(np.abs(audio)) < 0.001


def test_real_time_pace_takes_the_file_duration(tmp_path: Path) -> None:
    tone = sine(60.0, 48000)
    path = write_wav(tmp_path / "c.wav", tone, tone, 48000)
    clock = FakeClock()
    delivered = collect(FileSource(path, clock=clock, sleep=clock.sleep), clock)
    assert abs(clock.now - 60.0) <= 1.0
    # no frame is delivered before its audio would have been captured live
    assert all(at >= frame.end_ms / 1000 - 1e-6 for at, frame in delivered)


def test_fast_mode_positions_do_not_depend_on_the_clock(tmp_path: Path) -> None:
    tone = sine(2.0, 16000)
    path = write_wav(tmp_path / "d.wav", tone, tone, 16000)
    jumps = itertools.count(0, 7.3)

    async def no_sleep(seconds: float) -> None:
        raise AssertionError("fast mode must not wait")

    fast = collect(FileSource(path, fast=True, clock=lambda: next(jumps), sleep=no_sleep))
    clock = FakeClock()
    paced = collect(FileSource(path, clock=clock, sleep=clock.sleep), clock)
    assert [f for _, f in fast] == [f for _, f in paced]
    assert [f.position_ms for _, f in fast] == list(range(0, 2000, 100))


def test_unreadable_file_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "not-audio.wav"
    path.write_text("hello")
    with pytest.raises(AudioError, match="not-audio.wav"):
        FileSource(path)
