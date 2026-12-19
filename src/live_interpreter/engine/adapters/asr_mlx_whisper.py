"""Whisper on Apple Silicon: batch decoding with word timestamps."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast

import numpy as np

from live_interpreter.engine.ports import Decoder, FloatAudio, Word

MODEL_FILES = ["config.json", "weights.*"]


def install(options: Mapping[str, Any]) -> None:
    from huggingface_hub import snapshot_download  # type: ignore[reportMissingImports]

    snapshot_download(options["model"], allow_patterns=MODEL_FILES)


def problem(options: Mapping[str, Any]) -> tuple[str, str | None] | None:
    """What keeps recognition from loading, with a fix (None: run li setup); None when ready."""
    try:
        import mlx_whisper  # type: ignore[reportMissingImports]  # noqa: F401
        from huggingface_hub import snapshot_download  # type: ignore[reportMissingImports]
    except ImportError as exc:
        return f"{exc.name} is not installed", "uv sync --extra engine-mlx"
    try:
        snapshot_download(options["model"], allow_patterns=MODEL_FILES, local_files_only=True)
    except Exception:  # LocalEntryNotFoundError, or a broken cache
        return "not downloaded", None
    return None


def load_decoder(options: Mapping[str, Any]) -> Decoder:
    import mlx_whisper  # type: ignore[reportMissingImports]
    from huggingface_hub import snapshot_download  # type: ignore[reportMissingImports]
    from huggingface_hub.errors import LocalEntryNotFoundError  # type: ignore[reportMissingImports]

    model = options["model"]
    try:
        path = snapshot_download(model, allow_patterns=MODEL_FILES, local_files_only=True)
    except LocalEntryNotFoundError as exc:
        raise RuntimeError(f"{model} is not downloaded; run li setup --profile mac") from exc

    def decode(audio: FloatAudio, prompt: str) -> list[Word]:
        result = mlx_whisper.transcribe(
            audio,
            path_or_hf_repo=path,
            language="en",
            temperature=0.0,
            word_timestamps=True,
            condition_on_previous_text=False,
            initial_prompt=prompt or None,
            verbose=None,
        )
        words: list[Word] = []
        for segment in cast(list[dict[str, Any]], result["segments"]):
            if segment["no_speech_prob"] > 0.6 and segment["avg_logprob"] < -1:
                continue
            for word in segment.get("words", ()):
                text = word["word"].strip()
                if text:
                    start = round(word["start"] * 1000)
                    end = round(word["end"] * 1000)
                    words.append(Word(text, start, end))
        return words

    decode(np.zeros(16_000, dtype=np.float32), "")  # load and warm up before reporting ready
    return decode
