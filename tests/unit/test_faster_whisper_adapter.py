"""The faster-whisper adapter against a stand-in `faster_whisper` module; no model runs."""

import sys
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from live_interpreter.cli import main
from live_interpreter.config import load_config
from live_interpreter.engine.adapters import asr_faster_whisper
from live_interpreter.engine.ports import Word


@dataclass
class FakeWord:
    word: str
    start: float
    end: float


@dataclass
class FakeSegment:
    words: list[FakeWord]
    no_speech_prob: float = 0.0
    avg_logprob: float = -0.2


class LocalEntryNotFoundError(Exception):
    pass


@dataclass
class FakeLibrary:
    downloaded: bool = True
    models: list[dict[str, Any]] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def download_model(self, name: str, local_files_only: bool = False) -> str:
        if local_files_only and not self.downloaded:
            raise LocalEntryNotFoundError(name)
        return f"/cache/{name}"

    def whisper_model(self, path: str, device: str, compute_type: str) -> Any:
        self.models.append({"path": path, "device": device, "compute_type": compute_type})
        library = self

        class Model:
            def transcribe(self, audio: np.ndarray, **options: Any) -> tuple[Any, None]:
                library.calls.append({"samples": len(audio), **options})
                segments = [
                    FakeSegment([FakeWord(" Hello", 0.12, 0.5), FakeWord(" world.", 0.5, 0.91)]),
                    FakeSegment([FakeWord(" noise", 1.0, 1.2)], no_speech_prob=0.9, avg_logprob=-2),
                    FakeSegment([FakeWord(" ", 1.3, 1.4)]),
                ]
                return iter(segments), None

        return Model()


@pytest.fixture
def library(monkeypatch: pytest.MonkeyPatch) -> FakeLibrary:
    fake = FakeLibrary()
    module = types.ModuleType("faster_whisper")
    module.download_model = fake.download_model  # type: ignore[attr-defined]
    module.WhisperModel = fake.whisper_model  # type: ignore[attr-defined]
    errors = types.ModuleType("huggingface_hub.errors")
    errors.LocalEntryNotFoundError = LocalEntryNotFoundError  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    monkeypatch.setitem(sys.modules, "huggingface_hub", types.ModuleType("huggingface_hub"))
    monkeypatch.setitem(sys.modules, "huggingface_hub.errors", errors)
    return fake


def gpu_options() -> dict[str, Any]:
    return dict(load_config(None).profiles["gpu"].asr.options)


def test_decoder_runs_on_cuda_and_returns_timed_words(library: FakeLibrary) -> None:
    decode = asr_faster_whisper.load_decoder(gpu_options())
    assert library.models == [
        {"path": "/cache/large-v3", "device": "cuda", "compute_type": "float16"}
    ]
    assert library.calls[0]["samples"] == 16_000  # warmed up before the engine reports ready
    words = decode(np.zeros(32_000, dtype=np.float32), "Earlier text.")
    assert words == [Word("Hello", 120, 500), Word("world.", 500, 910)]
    options = library.calls[-1]
    assert options["language"] == "en" and options["word_timestamps"]
    assert options["initial_prompt"] == "Earlier text." and not options["vad_filter"]


def test_missing_model_names_the_setup_command(library: FakeLibrary) -> None:
    library.downloaded = False
    with pytest.raises(RuntimeError, match="li setup --profile gpu"):
        asr_faster_whisper.load_decoder(gpu_options())
    assert asr_faster_whisper.problem(gpu_options()) == ("not downloaded", None)
    library.downloaded = True
    assert asr_faster_whisper.problem(gpu_options()) is None


def test_missing_library_names_the_cuda_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "faster_whisper", None)  # import fails
    assert asr_faster_whisper.problem(gpu_options()) == (
        "faster_whisper is not installed",
        "uv sync --extra engine-cuda",
    )


def test_gpu_profile_defaults() -> None:
    profile = load_config(None).profiles["gpu"]
    assert (profile.asr.adapter, profile.asr.options["step_ms"]) == ("faster-whisper", 500)
    assert profile.mt is not None
    assert profile.mt.options["base_url"] == "http://127.0.0.1:8000/v1"
    assert profile.mt.options["timeout_ms"] == 1500


def test_setup_without_the_cuda_libraries_names_the_extra(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    def setup_profile(profile: object) -> None:
        raise ImportError("No module named 'faster_whisper'", name="faster_whisper")

    monkeypatch.setattr("live_interpreter.engine.models.setup_profile", setup_profile)
    config = tmp_path / "config.toml"
    config.write_text("")
    assert main(["--config", str(config), "setup", "--profile", "gpu"]) == 1
    assert "uv sync --extra engine-cuda" in capsys.readouterr().err
