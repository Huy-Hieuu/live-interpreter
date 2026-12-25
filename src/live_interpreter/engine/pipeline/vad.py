"""Silero inference is shared; recurrent state and the speech gate belong to one stream."""

from __future__ import annotations

import hashlib
import os
import sys
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import numpy as np

from live_interpreter.engine.ports import FloatAudio
from live_interpreter.protocol import SAMPLE_RATE

FRAME = 512  # Silero's frame size at 16 kHz (32 ms)
PAUSE = SAMPLE_RATE * 600 // 1000
SHORT_PAUSE = SAMPLE_RATE * 160 // 1000
PREROLL_FRAMES = 16  # Keep about 0.5 s of onset while Silero's probability rises.
MODEL_FILE = "silero-v5.1.2.onnx"
MODEL_SHA256 = "2623a2953f6ff3d2c1e61740c6cdb7168133479b267dfef114a4a3cc5bdd788f"
MODEL_URL = (
    "https://raw.githubusercontent.com/snakers4/silero-vad/"
    "v5.1.2/src/silero_vad/data/silero_vad.onnx"
)


def silero_path() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / (
        "Library/Caches" if sys.platform == "darwin" else ".cache"
    )
    return Path(base) / "live-interpreter" / MODEL_FILE


def install_silero() -> Path:
    path = silero_path()
    if path.is_file():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as temp:
        pending = Path(temp) / MODEL_FILE
        with urlopen(MODEL_URL, timeout=30) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != MODEL_SHA256:
            raise ValueError(f"checksum mismatch: {MODEL_FILE}")
        pending.write_bytes(data)
        pending.replace(path)
    return path


@dataclass(frozen=True)
class Speech:
    start: int  # sample position in the input stream
    audio: FloatAudio


@dataclass(frozen=True)
class Quiet:
    settled: int  # samples before this are now safe to commit
    pause: bool = False


@dataclass(frozen=True)
class Voice:
    """Speech starts or goes on, or it pauses; `at` is where that happened."""

    speaking: bool
    at: int


type Heard = Speech | Quiet | Voice


class VoiceActivity:
    def __init__(
        self,
        probability: Callable[[FloatAudio], float],
        position: int = 0,
        *,
        preroll_frames: int = PREROLL_FRAMES,
    ) -> None:
        self.probability = probability
        self.position = position
        self._preroll_frames = preroll_frames
        self._active = False
        self._waiting: deque[Speech] = deque()
        self._tail = np.empty(0, dtype=np.float32)

    def _frame(self, audio: FloatAudio, probability: float, out: list[Heard]) -> None:
        start = self.position
        self.position += len(audio)
        waited = start - self._waiting[0].start if self._waiting else 0
        if probability >= (0.35 if self._active else 0.5):
            if not self._active or waited >= SHORT_PAUSE:
                out.append(Voice(True, start))
            out.extend(self._waiting)
            self._waiting.clear()
            out.append(Speech(start, audio))
            self._active = True
            return
        self._waiting.append(Speech(start, audio))
        quiet_for = self.position - self._waiting[0].start
        if self._active and quiet_for >= SHORT_PAUSE > quiet_for - len(audio):
            out.append(Voice(False, self._waiting[0].start))
        pause = self._active and quiet_for >= PAUSE
        if self._active and not pause:
            return
        self._active = False
        while len(self._waiting) > self._preroll_frames:
            self._waiting.popleft()
        # Preroll may still become speech on the next positive frame.
        quiet = Quiet(self._waiting[0].start, pause)
        if out and isinstance(previous := out[-1], Quiet):
            out[-1] = Quiet(quiet.settled, previous.pause or pause)
        else:
            out.append(quiet)

    def push(self, audio: FloatAudio) -> list[Heard]:
        if len(self._tail):
            audio = np.concatenate((self._tail, audio))
        whole = len(audio) // FRAME * FRAME
        out: list[Heard] = []
        for start in range(0, whole, FRAME):
            frame = audio[start : start + FRAME]
            score = self.probability(frame)
            self._frame(frame, score if frame.any() else 0.0, out)
        self._tail = audio[whole:].copy()
        return out

    def finish(self) -> list[Heard]:
        out: list[Heard] = []
        if len(self._tail):
            padded = np.pad(self._tail, (0, FRAME - len(self._tail)))
            score = self.probability(padded)
            self._frame(self._tail, score if self._tail.any() else 0.0, out)
        # The caller finalises active speech before committing this trailing silence.
        self._waiting.clear()
        return out


class Silero:
    def __init__(self, path: Path, *, preroll_frames: int = PREROLL_FRAMES) -> None:
        if not path.is_file():
            raise RuntimeError(f"Silero VAD missing at {path}; run li setup --profile mac")
        import onnxruntime as ort  # type: ignore[reportMissingImports]

        opts = ort.SessionOptions()
        opts.inter_op_num_threads = opts.intra_op_num_threads = 1
        self._session = ort.InferenceSession(
            str(path), sess_options=opts, providers=["CPUExecutionProvider"]
        )
        self._preroll_frames = preroll_frames

    def new_stream(self, position: int = 0) -> VoiceActivity:
        state = np.zeros((2, 1, 128), dtype=np.float32)
        inputs = np.zeros((1, 64 + FRAME), dtype=np.float32)
        rate = np.array(SAMPLE_RATE, dtype=np.int64)

        def probability(frame: FloatAudio) -> float:
            nonlocal state
            inputs[0, 64:] = frame
            result, state = self._session.run(None, {"input": inputs, "state": state, "sr": rate})
            inputs[0, :64] = frame[-64:]
            return float(np.asarray(result).item())

        return VoiceActivity(probability, position, preroll_frames=self._preroll_frames)
