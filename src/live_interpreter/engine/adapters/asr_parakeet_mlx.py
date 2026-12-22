"""NVIDIA Parakeet TDT on Apple Silicon: batch decoding with word timestamps."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np

from live_interpreter.engine.ports import Decoder, FloatAudio, Word

MODEL_FILES = ["config.json", "model.safetensors"]
CACHE_LIMIT = 256 << 20  # MLX keeps freed buffers; uncapped they add about 2 GB at no speed gain
# Keep 1.5 s before speech is detected: quiet onsets cross the threshold late, and Parakeet
# does not invent text on the extra silence.
# shortcut: a fixed lookback; onsets detected later still lose words, fix in speech detection.
VAD_PREROLL_FRAMES = 48


def install(options: Mapping[str, Any]) -> None:
    from huggingface_hub import snapshot_download  # type: ignore[reportMissingImports]

    snapshot_download(options["model"], allow_patterns=MODEL_FILES)


def problem(options: Mapping[str, Any]) -> tuple[str, str | None] | None:
    """What keeps recognition from loading, with a fix (None: run li setup); None when ready."""
    try:
        import parakeet_mlx  # type: ignore[reportMissingImports]  # noqa: F401
        from huggingface_hub import snapshot_download  # type: ignore[reportMissingImports]
    except ImportError as exc:
        return f"{exc.name} is not installed", "uv sync --extra engine-mlx"
    try:
        snapshot_download(options["model"], allow_patterns=MODEL_FILES, local_files_only=True)
    except Exception:  # LocalEntryNotFoundError, or a broken cache
        return "not downloaded", None
    return None


def words_of(tokens: list[Any]) -> list[Word]:
    """Join subword tokens into words; a token that starts with a space starts a word."""
    words: list[Word] = []
    text, start, end = "", 0.0, 0.0
    for token in tokens:
        if token.text.startswith(" ") and text.strip():
            words.append(Word(text.strip(), round(start * 1000), round(end * 1000)))
            text = ""
        if not text.strip():
            start = token.start
        text += token.text
        end = token.end
    if text.strip():
        words.append(Word(text.strip(), round(start * 1000), round(end * 1000)))
    return words


def load_decoder(options: Mapping[str, Any]) -> Decoder:
    import mlx.core as mx  # type: ignore[reportMissingImports]
    from huggingface_hub import snapshot_download  # type: ignore[reportMissingImports]
    from huggingface_hub.errors import LocalEntryNotFoundError  # type: ignore[reportMissingImports]
    from parakeet_mlx import from_pretrained  # type: ignore[reportMissingImports]
    from parakeet_mlx.audio import get_logmel  # type: ignore[reportMissingImports]

    name = options["model"]
    try:
        path = snapshot_download(name, allow_patterns=MODEL_FILES, local_files_only=True)
    except LocalEntryNotFoundError as exc:
        raise RuntimeError(f"{name} is not downloaded; run li setup --profile mac") from exc
    model = from_pretrained(path)
    mx.set_cache_limit(CACHE_LIMIT)

    def decode(audio: FloatAudio, prompt: str) -> list[Word]:
        # Parakeet takes no text prompt; agreement between decodes keeps the text stable.
        mel = get_logmel(mx.array(audio), model.preprocessor_config)
        return words_of(model.generate(mel)[0].tokens)

    decode(np.zeros(16_000, dtype=np.float32), "")  # load and warm up before reporting ready
    return decode
