"""Whisper on NVIDIA GPUs with CTranslate2 (faster-whisper): batch decoding with word
timestamps."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np

from live_interpreter.engine.ports import Decoder, FloatAudio, Word

INSTALL_HINT = "uv sync --extra engine-cuda"


def install(options: Mapping[str, Any]) -> None:
    from faster_whisper import download_model  # type: ignore[reportMissingImports]

    download_model(options["model"])


def problem(options: Mapping[str, Any]) -> tuple[str, str | None] | None:
    """What keeps recognition from loading, with a fix (None: run li setup); None when ready."""
    try:
        from faster_whisper import download_model  # type: ignore[reportMissingImports]
    except ImportError as exc:
        return f"{exc.name} is not installed", INSTALL_HINT
    try:
        download_model(options["model"], local_files_only=True)
    except Exception:  # LocalEntryNotFoundError, or a broken cache
        return "not downloaded", None
    return None


def load_decoder(options: Mapping[str, Any]) -> Decoder:
    from faster_whisper import WhisperModel, download_model  # type: ignore[reportMissingImports]
    from huggingface_hub.errors import LocalEntryNotFoundError  # type: ignore[reportMissingImports]

    model = options["model"]
    try:
        path = download_model(model, local_files_only=True)
    except LocalEntryNotFoundError as exc:
        raise RuntimeError(f"{model} is not downloaded; run li setup --profile gpu") from exc
    whisper = WhisperModel(
        path,
        device=options.get("device", "cuda"),
        compute_type=options.get("compute_type", "float16"),
    )

    def decode(audio: FloatAudio, prompt: str) -> list[Word]:
        segments, _ = whisper.transcribe(
            audio,
            language="en",
            beam_size=options.get("beam_size", 5),
            temperature=0.0,
            word_timestamps=True,
            condition_on_previous_text=False,
            initial_prompt=prompt or None,
            vad_filter=False,  # the engine's own voice activity detection already cut the audio
        )
        words: list[Word] = []
        for segment in segments:
            if segment.no_speech_prob > 0.6 and segment.avg_logprob < -1:
                continue
            for word in segment.words or ():
                text = word.word.strip()
                if text:
                    words.append(Word(text, round(word.start * 1000), round(word.end * 1000)))
        return words

    decode(np.zeros(16_000, dtype=np.float32), "")  # load and warm up before reporting ready
    return decode
