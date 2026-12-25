"""Evaluation reports: building them, and checking them against spec limits and baselines."""

from __future__ import annotations

import platform
import subprocess
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from live_interpreter.protocol import EngineInfo

from .datasets import REVISION

MAX_REGRESSION = 0.01  # word error rate, absolute
MAX_CHRF_DROP = 1.0
MIN_CHRF = 50.0
MIN_TIME_ACCURACY = 0.95
PAUSE_P50 = 600  # until the client learns that the speaker stopped


@dataclass(frozen=True)
class Limits:
    wer: float
    first_partial_p50: int
    final_p50: int
    final_p95: int
    translation_p50: int
    translation_p95: int
    caption_p50: int
    caption_p95: int


# From the speech-recognition, translation and live-captions specs, per reference profile.
LIMITS = {
    "mac": Limits(0.10, 2500, 2000, 4000, 1500, 3000, caption_p50=3500, caption_p95=7000),
    "gpu": Limits(0.08, 1500, 1000, 2000, 500, 1500, caption_p50=1500, caption_p95=3500),
}


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool | None  # None when the check does not apply
    detail: str


def _run(*command: str) -> str | None:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=5).stdout.strip()
    except OSError:
        return None


def hardware() -> dict[str, Any]:
    info: dict[str, Any] = {"system": f"{platform.system()} {platform.release()}"}
    if platform.system() == "Darwin":
        info["model"] = _run("sysctl", "-n", "hw.model")
        info["cpu"] = _run("sysctl", "-n", "machdep.cpu.brand_string")
        memory = _run("sysctl", "-n", "hw.memsize")
        info["memory_gb"] = round(int(memory) / 2**30) if memory else None
    else:
        info["cpu"] = platform.processor() or platform.machine()
        gpus = _run("nvidia-smi", "--query-gpu=name", "--format=csv,noheader")
        info["gpus"] = gpus.splitlines() if gpus else []
    return info


def build(
    engine: EngineInfo, pace: str, metrics: dict[str, Any], path: str = "engine"
) -> dict[str, Any]:
    """`path` is "engine" for a replay straight to the engine, "client" through the client."""
    return {
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "engine": asdict(engine),
        "hardware": hardware(),
        "dataset": {"name": "google/fleurs en_us test", "revision": REVISION},
        "pace": pace,
        "path": path,
        **metrics,
    }


def _at_most(name: str, value: float | None, limit: float) -> Check:
    if value is None:
        return Check(name, False, f"not measured (limit {limit})")
    return Check(name, value <= limit, f"{value} (limit {limit})")


def _at_least(name: str, value: float, limit: float) -> Check:
    return Check(name, value >= limit, f"{value} (at least {limit})")


def check(report: dict[str, Any], baseline: dict[str, Any] | None) -> list[Check]:
    checks = [
        Check(
            "time accuracy",
            report["time_accuracy"] >= MIN_TIME_ACCURACY,
            f"{report['time_accuracy']} (at least {MIN_TIME_ACCURACY})",
        ),
        Check(
            "non-speech segments",
            report["nonspeech_segments"] == 0,
            f"{report['nonspeech_segments']} (none allowed)",
        ),
    ]
    chrf = report.get("chrf")
    if chrf is None:
        checks.append(Check("translation", None, "skipped: the engine has no translation model"))
    else:
        checks.append(_at_least("chrF", chrf, MIN_CHRF))
    limits = LIMITS.get(report["engine"]["profile"])
    if limits:
        checks.append(_at_most("word error rate", report["wer"], limits.wer))
        if report["pace"] == "realtime":
            first, final = report["first_partial_ms"] or {}, report["final_ms"] or {}
            checks += [
                _at_most("first partial p50 ms", first.get("p50"), limits.first_partial_p50),
                _at_most("final p50 ms", final.get("p50"), limits.final_p50),
                _at_most("final p95 ms", final.get("p95"), limits.final_p95),
                _at_most("pause p50 ms", (report["pause_ms"] or {}).get("p50"), PAUSE_P50),
            ]
            if chrf is not None:
                translation = report["translation_ms"] or {}
                checks += [
                    _at_most("translation p50 ms", translation.get("p50"), limits.translation_p50),
                    _at_most("translation p95 ms", translation.get("p95"), limits.translation_p95),
                ]
            if report.get("path") == "client":
                caption = report["caption_ms"] or {}
                checks += [
                    _at_most("caption p50 ms", caption.get("p50"), limits.caption_p50),
                    _at_most("caption p95 ms", caption.get("p95"), limits.caption_p95),
                ]
            else:
                checks.append(Check("caption latency", None, "skipped: measure with --client"))
        else:
            checks.append(Check("latency", None, "skipped: the replay was not at real time"))
    else:
        checks.append(Check("spec limits", None, "skipped: no limits for this profile"))
    if baseline is None:
        checks.append(Check("baseline", None, "skipped: no baseline"))
    else:
        allowed = round(baseline["wer"] + MAX_REGRESSION, 4)
        checks.append(_at_most("word error rate against baseline", report["wer"], allowed))
        if chrf is not None and baseline.get("chrf") is not None:
            least = round(baseline["chrf"] - MAX_CHRF_DROP, 2)
            checks.append(_at_least("chrF against baseline", chrf, least))
    return checks


def default_baseline(report: dict[str, Any]) -> Path:
    return Path("eval/baselines") / f"{report['engine']['profile']}.json"
