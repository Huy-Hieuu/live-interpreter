"""Model host: resolves the profile's adapters, loads each model once per engine process,
and runs recognition calls of all streams one at a time on one worker thread."""

from __future__ import annotations

import asyncio
import importlib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from types import ModuleType
from typing import NamedTuple

from live_interpreter import __version__
from live_interpreter.config import AdapterSpec, Profile, redact
from live_interpreter.protocol import EngineInfo

from .pipeline.local_agreement import LocalAgreement
from .pipeline.translation import TranslationBackend
from .pipeline.vad import PREROLL_FRAMES, Silero, install_silero, silero_path
from .ports import Transcriber, TranscriberModel, Translator

# Adapter name in the configuration -> module in engine/adapters, imported only when selected.
ASR_ADAPTERS = {
    "fake": "fake",
    "mlx-whisper": "asr_mlx_whisper",
    "parakeet-mlx": "asr_parakeet_mlx",
    "faster-whisper": "asr_faster_whisper",
}
MT_ADAPTERS = {"fake": "fake", "openai": "mt_openai"}


class EngineError(Exception):
    """The engine cannot start with this profile."""


def _adapter_module(registry: dict[str, str], spec: AdapterSpec, kind: str) -> ModuleType:
    module = registry.get(spec.adapter)
    if module is None:
        known = ", ".join(registry)
        raise EngineError(f"unknown {kind} adapter {spec.adapter!r} (known: {known})")
    return importlib.import_module(f"{__package__}.adapters.{module}")


def setup_profile(profile: Profile) -> None:
    """Download the models of a profile; raises on failure."""
    asr = profile.asr
    adapter = _adapter_module(ASR_ADAPTERS, asr, "recognition")
    if asr.adapter != "fake":
        install_silero()
        adapter.install(asr.options)
    if profile.mt and profile.mt.adapter != "fake":
        _adapter_module(MT_ADAPTERS, profile.mt, "translation").install(profile.mt.options)


def load_translator(spec: AdapterSpec) -> Translator:
    return _adapter_module(MT_ADAPTERS, spec, "translation").load_translator(spec.options)


class Finding(NamedTuple):
    item: str
    problem: str | None = None  # None: fine
    fix: str | None = None


def check_profile(profile: Profile) -> list[Finding]:
    """Whether the models of a profile are present and the translation server answers."""
    setup = f"run li setup --profile {profile.name}"
    findings: list[Finding] = []
    if profile.asr.adapter != "fake":
        missing = "not downloaded" if not silero_path().is_file() else None
        findings.append(Finding("voice activity model Silero", missing))
    kinds = (("recognition", ASR_ADAPTERS, profile.asr), ("translation", MT_ADAPTERS, profile.mt))
    for kind, registry, spec in kinds:
        if spec is None:
            findings.append(Finding(f"{kind}: none in profile {profile.name}"))
            continue
        item = f"{kind} model {spec.describe()}"
        try:
            module = _adapter_module(registry, spec, kind)
        except EngineError as exc:
            findings.append(Finding(item, str(exc), "fix the profile in the configuration"))
            continue
        found = module.problem(spec.options) if hasattr(module, "problem") else None
        findings.append(Finding(item, *found) if found else Finding(item))
    return [f._replace(fix=f.fix or setup) if f.problem else f for f in findings]


class ModelHost:
    def __init__(self, profile: Profile) -> None:
        self.profile = profile
        self._asr_module = _adapter_module(ASR_ADAPTERS, profile.asr, "recognition")
        self._mt_module = profile.mt and _adapter_module(MT_ADAPTERS, profile.mt, "translation")
        self.asr_model: TranscriberModel | None = None
        self.vad_model: Silero | None = None
        self.translation: TranslationBackend | None = None
        # One worker: the accelerator is never oversubscribed, calls are served in order.
        self._asr_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="asr")

    async def load(self) -> None:
        """Load the models; slow, so it runs in a thread while the health check says `loading`."""
        asr = self.profile.asr
        if asr.adapter == "fake":
            self.asr_model = await self.run_asr(
                lambda: self._asr_module.load_transcriber(asr.options)
            )
        else:
            step = asr.options.get("step_ms", 1000)
            if type(step) is not int or not 1 <= step <= 2500:
                raise EngineError("recognition step_ms must be an integer between 1 and 2500")
            preroll = getattr(self._asr_module, "VAD_PREROLL_FRAMES", PREROLL_FRAMES)
            self.vad_model = await self.run_asr(
                lambda: Silero(silero_path(), preroll_frames=preroll)
            )
            decoder = await self.run_asr(lambda: self._asr_module.load_decoder(asr.options))
            self.asr_model = LocalAgreement(decoder, step)
        if self._mt_module and (mt := self.profile.mt):
            translator = await asyncio.to_thread(load_translator, mt)
            self.translation = TranslationBackend(
                translator, mt.options.get("timeout_ms", 3000) / 1000
            )
            await self.translation.check()  # unavailable is not fatal; it is checked again later

    def new_transcriber(self) -> Transcriber:
        assert self.asr_model is not None, "models are not loaded"
        return self.asr_model.new_stream()

    async def run_asr[T](self, call: Callable[[], T]) -> T:
        return await asyncio.get_running_loop().run_in_executor(self._asr_worker, call)

    def info(self) -> EngineInfo:
        mt = self.profile.mt
        return EngineInfo(
            version=__version__,
            profile=redact(self.profile.name),
            asr=self.profile.asr.describe(),
            mt=mt.describe() if mt else None,
            mt_available=self.translation is not None and self.translation.available,
        )
