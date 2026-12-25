import asyncio
import os
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from support import run_stream, silence, tone
from websockets.asyncio.server import serve

from live_interpreter.config import load_config
from live_interpreter.engine.models import ModelHost
from live_interpreter.engine.pipeline.vad import (
    FRAME,
    PREROLL_FRAMES,
    Quiet,
    Silero,
    Speech,
    Voice,
    VoiceActivity,
    silero_path,
)
from live_interpreter.engine.server import Engine
from live_interpreter.eval.datasets import DEFAULT_CACHE, load_samples
from live_interpreter.protocol import SAMPLE_RATE, Final, Partial, Stats


def test_quiet_advances_without_discarding_the_preroll() -> None:
    gate = VoiceActivity(lambda frame: float(frame.max()))
    (quiet,) = gate.push(np.zeros(FRAME * (PREROLL_FRAMES + 5), dtype=np.float32))
    assert isinstance(quiet, Quiet) and quiet.settled == FRAME * 5
    speech = gate.push(np.ones(FRAME, dtype=np.float32))
    assert speech[0] == Voice(True, FRAME * (PREROLL_FRAMES + 5))
    assert isinstance(first := speech[1], Speech)
    assert first.start == quiet.settled
    assert sum(len(e.audio) for e in speech if isinstance(e, Speech)) == FRAME * (
        PREROLL_FRAMES + 1
    )


def test_longer_preroll_recovers_audio_before_a_quiet_onset_crosses_threshold() -> None:
    gate = VoiceActivity(lambda frame: float(frame.max()), preroll_frames=48)
    gate.push(np.zeros(FRAME * 12, dtype=np.float32))
    weak_speech = np.full(FRAME * 32, 0.1, dtype=np.float32)
    (quiet,) = gate.push(weak_speech)
    assert isinstance(quiet, Quiet)

    speech = gate.push(np.ones(FRAME, dtype=np.float32))
    recovered = np.concatenate([event.audio for event in speech if isinstance(event, Speech)])
    np.testing.assert_array_equal(recovered[FRAME * 12 : -FRAME], weak_speech)


def test_pause_requires_600_ms_of_inactive_frames() -> None:
    gate = VoiceActivity(lambda frame: float(frame.max()))
    gate.push(np.ones(FRAME, dtype=np.float32))
    events = gate.push(np.zeros(18 * FRAME, dtype=np.float32))  # 576 ms
    assert not any(isinstance(event, Quiet) for event in events)
    (pause,) = gate.push(np.zeros(FRAME, dtype=np.float32))
    assert isinstance(pause, Quiet) and pause.pause  # 608 ms, first frame after 600 ms
    (quiet,) = gate.push(np.zeros(FRAME, dtype=np.float32))
    assert isinstance(quiet, Quiet) and not quiet.pause
    assert quiet.settled > pause.settled


def test_a_short_pause_is_reported_once_and_so_is_its_end() -> None:
    gate = VoiceActivity(lambda frame: float(frame.max()))

    def voice(level: int, frames: int) -> list[Voice]:
        events = gate.push(np.full(frames * FRAME, level, dtype=np.float32))
        return [event for event in events if isinstance(event, Voice)]

    assert voice(1, 10) == [Voice(True, 0)]
    assert not voice(0, 4)  # 128 ms: the gap between two words
    assert not voice(1, 1)
    assert not voice(0, 4)
    assert voice(0, 1) == [Voice(False, 15 * FRAME)]
    assert not voice(0, 5)
    assert voice(1, 1) == [Voice(True, 25 * FRAME)]
    assert voice(0, 30) == [Voice(False, 26 * FRAME)]  # also when the utterance ends


@pytest.mark.real_model
def test_silero_gates_public_speech_and_reports_a_pause() -> None:
    model = Silero(silero_path())
    cache = Path(os.getenv("LI_EVAL_CACHE", str(DEFAULT_CACHE)))
    sample = load_samples(cache)[0]
    audio, rate = sf.read(sample.audio, dtype="float32")
    assert rate == SAMPLE_RATE and audio.ndim == 1
    gate = model.new_stream()
    joined = np.concatenate((audio, np.zeros(9600), audio)).astype(np.float32)
    activity = gate.push(joined)
    assert any(isinstance(e, Speech) and e.start < len(audio) for e in activity)
    assert any(isinstance(e, Speech) and e.start >= len(audio) + 9600 for e in activity)
    assert any(isinstance(e, Quiet) and e.pause for e in activity)


@pytest.mark.real_model
def test_silero_silence_and_tone_advance_committed_position() -> None:
    async def exercise() -> None:
        host = ModelHost(load_config().profiles["fake"])
        await host.load()
        host.vad_model = Silero(silero_path())
        engine = Engine(host, token=None)
        engine.state = "ready"
        async with serve(engine.handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            for audio, duration_ms in ((silence(60), 60_000), (tone(15), 15_000)):
                result = await run_stream(f"ws://127.0.0.1:{port}", audio, translate=False)
                assert not result.of(Partial) and not result.of(Final)
                assert result.of(Stats)[-1].committed_ms == duration_ms

    asyncio.run(exercise())
