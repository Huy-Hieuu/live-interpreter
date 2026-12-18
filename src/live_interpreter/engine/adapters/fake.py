"""Deterministic fake models for tests."""

import time
from collections.abc import Mapping
from typing import Any


class FakeModel:
    def __init__(self, options: Mapping[str, Any]) -> None:
        # `load_ms` simulates a slow model load, to observe the `loading` health state.
        time.sleep(options.get("load_ms", 0) / 1000)


class FakeTranslator:
    pass


def load_transcriber(options: Mapping[str, Any]) -> FakeModel:
    return FakeModel(options)


def load_translator(options: Mapping[str, Any]) -> FakeTranslator:
    return FakeTranslator()
