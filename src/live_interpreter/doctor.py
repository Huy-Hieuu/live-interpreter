"""`li doctor`: what keeps a session from running, and how to fix it."""

from __future__ import annotations

import asyncio
import sys

from live_interpreter.client.audio import AudioError
from live_interpreter.client.audio.tap import BUILD_HINT, find_helper, permission_help, permissions
from live_interpreter.client.endpoints import health
from live_interpreter.config import Config, redact
from live_interpreter.engine.models import Finding, check_profile


def endpoint_findings(config: Config) -> list[Finding]:
    findings: list[Finding] = []
    checked: set[str] = set()
    for endpoint in config.endpoints:
        if endpoint.url:
            item = f"endpoint {endpoint.name} at {endpoint.url}"
            state = asyncio.run(health(endpoint.url))
            if state is None:
                findings.append(
                    Finding(item, "does not answer", "start the engine there and check the URL")
                )
            elif state["state"] != "ready":
                findings.append(Finding(item, "is loading its models", "wait, then check again"))
            elif not state["engine"]["mt_available"]:
                findings.append(Finding(item, "translation is unavailable", "start its LLM server"))
            else:
                findings.append(Finding(f"{item}: ready, profile {state['engine']['profile']}"))
            continue
        assert endpoint.profile is not None
        findings.append(
            Finding(f"endpoint {endpoint.name}: local engine, profile {endpoint.profile}")
        )
        if endpoint.profile not in checked:
            checked.add(endpoint.profile)
            findings += check_profile(config.profiles[endpoint.profile])
    return findings


def capture_findings(config: Config) -> list[Finding]:
    """The capture helper and the permissions a live session needs."""
    if sys.platform != "darwin":
        return [Finding("live capture: not checked, it needs macOS")]
    helper = find_helper()
    if helper is None:
        return [Finding("capture helper audiotap", "is missing", BUILD_HINT)]
    try:
        states = permissions(helper)
    except AudioError as exc:
        return [Finding(f"capture helper {helper}", str(exc), BUILD_HINT)]
    findings = [Finding(f"capture helper {helper}")]
    wanted = {"system-audio": "system audio recording"}
    if config.mic:
        wanted["microphone"] = "microphone"
    for permission, item in wanted.items():
        state = states.get(permission, "unknown")
        if state == "denied":
            findings.append(Finding(item, "is not allowed", permission_help(permission)))
        elif state == "granted":
            findings.append(Finding(f"{item}: allowed"))
        else:  # macOS asks on the first capture
            findings.append(Finding(f"{item}: {state}, macOS asks at the first li start"))
    return findings


def report(findings: list[Finding]) -> int:
    """Print one line per finding, with the fix under each problem; 1 when any failed."""
    for finding in findings:
        if finding.problem is None:
            print(redact(f"ok    {finding.item}"))
        else:
            print(redact(f"FAIL  {finding.item}: {finding.problem}"))
            print(redact(f"      fix: {finding.fix}"))
    return 1 if any(f.problem for f in findings) else 0
