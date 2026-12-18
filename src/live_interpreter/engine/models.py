"""Model host: resolves the profile's adapters, loads each model once per engine process,
and runs recognition calls of all streams one at a time on one worker thread."""

from __future__ import annotations

import asyncio
import importlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from types import ModuleType

from live_interpreter import __version__
from live_interpreter.config import AdapterSpec, Profile
from live_interpreter.protocol import EngineInfo

from .pipeline.vad import Silero, silero_path
from .ports import Transcriber, TranscriberModel, Translator

# Adapter name in the configuration -> module in engine/adapters, imported only when selected.
ASR_ADAPTERS = {"fake": "fake"}
MT_ADAPTERS = {"fake": "fake"}


class EngineError(Exception):
    """The engine cannot start with this profile."""


def _adapter_module(registry: dict[str, str], spec: AdapterSpec, kind: str) -> ModuleType:
    module = registry.get(spec.adapter)
    if module is None:
        known = ", ".join(registry)
        raise EngineError(f"unknown {kind} adapter {spec.adapter!r} (known: {known})")
    return importlib.import_module(f"{__package__}.adapters.{module}")


class ModelHost:
    def __init__(self, profile: Profile) -> None:
        self.profile = profile
        self._asr_module = _adapter_module(ASR_ADAPTERS, profile.asr, "recognition")
        self._mt_module = profile.mt and _adapter_module(MT_ADAPTERS, profile.mt, "translation")
        self.asr_model: TranscriberModel | None = None
        self.vad_model: Silero | None = None
        self.translator: Translator | None = None
        # One worker: the accelerator is never oversubscribed, calls are served in order.
        self._asr_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="asr")

    async def load(self) -> None:
        """Load the models; slow, so it runs in a thread while the health check says `loading`."""
        self.asr_model = await asyncio.to_thread(
            self._asr_module.load_transcriber, self.profile.asr.options
        )
        if self.profile.asr.adapter != "fake":
            self.vad_model = await asyncio.to_thread(Silero, silero_path())
        if self._mt_module and self.profile.mt:
            self.translator = await asyncio.to_thread(
                self._mt_module.load_translator, self.profile.mt.options
            )

    def new_transcriber(self) -> Transcriber:
        assert self.asr_model is not None, "models are not loaded"
        return self.asr_model.new_stream()

    async def run_asr[T](self, call: Callable[[], T]) -> T:
        return await asyncio.get_running_loop().run_in_executor(self._asr_worker, call)

    def info(self) -> EngineInfo:
        mt = self.profile.mt
        return EngineInfo(
            version=__version__,
            profile=self.profile.name,
            asr=self.profile.asr.describe(),
            mt=mt.describe() if mt else None,
            mt_available=self.translator is not None,
        )
