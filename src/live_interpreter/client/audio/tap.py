"""Audio from the `audiotap` helper, restarted when it stops: system or application audio, and
the microphone."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path

from live_interpreter.protocol import BYTES_PER_SAMPLE, SAMPLE_RATE

from .source import FRAME_BYTES, AudioError, Chunker, Frame, SessionClock

HELPER_ENV = "LI_AUDIOTAP"  # path of the helper, for tests and custom builds
BUILD_HINT = "build it with native/audiotap/build.sh"
RESTART_DELAY_S = 0.5  # the spec allows 3 s from the stop to resumed capture
SILENCE_WARNING_S = 30
MAX_FAILED_STARTS = 3  # in a row without any audio
EXIT_PERMISSION = 2
SETTINGS = "System Settings > Privacy & Security > Screen & System Audio Recording"
REASONS = {3: "the audio device changed", 4: "the application's audio processes changed"}
_TERMINALS = {"Apple_Terminal": "Terminal", "iTerm.app": "iTerm", "vscode": "Visual Studio Code"}


def terminal_app() -> str:
    """The application macOS asks permission for when li runs in a terminal."""
    program = os.environ.get("TERM_PROGRAM")
    return _TERMINALS.get(program, program) if program else "the application that runs li"


def permission_help(permission: str) -> str:
    """Where to grant a permission; macOS attributes it to the terminal application."""
    if permission == "microphone":
        where = "System Settings > Privacy & Security > Microphone"
    else:
        where = f"{SETTINGS}, under System Audio Recording Only"
    return f"allow {terminal_app()} in {where}, then start li again"


def find_helper() -> Path | None:
    if path := os.environ.get(HELPER_ENV):
        return Path(path)
    if path := shutil.which("audiotap"):
        return Path(path)
    # the build output of a source checkout, where uv installs the project in editable mode
    built = Path(__file__).resolve().parents[4] / "native/audiotap/.build/release/audiotap"
    return built if built.is_file() else None


def helper_path() -> Path:
    helper = find_helper()
    if helper is None or not helper.is_file():
        raise AudioError(f"the capture helper audiotap is missing; {BUILD_HINT}")
    return helper


def _run(helper: Path, option: str) -> list[str]:
    try:
        done = subprocess.run([helper, option], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AudioError(f"the capture helper does not run ({exc}); {BUILD_HINT}") from exc
    if done.returncode:
        raise AudioError(f"the capture helper failed: {done.stderr.strip()}")
    return done.stdout.splitlines()


def running_apps(helper: Path) -> list[tuple[str, str]]:
    """Running applications as (bundle identifier, name)."""
    lines = _run(helper, "--list-apps")
    return [(bundle, name) for bundle, _, name in (line.partition("\t") for line in lines)]


def permissions(helper: Path) -> dict[str, str]:
    """`system-audio` and `microphone`: granted, denied, not-determined or unknown."""
    return dict(line.split(" ", 1) for line in _run(helper, "--check") if " " in line)


def resolve_app(helper: Path, name: str) -> tuple[str, str]:
    """The running application a user means, by name or bundle identifier."""
    apps = running_apps(helper)
    wanted = name.casefold()
    exact = [app for app in apps if wanted in (app[0].casefold(), app[1].casefold())]
    found = exact or [app for app in apps if wanted in app[1].casefold()]
    if len(found) == 1 or exact:
        return found[0]
    if found:
        names = ", ".join(app[1] for app in found)
        raise AudioError(f"{name!r} matches several applications ({names}); give the full name")
    raise AudioError(f"application {name!r} is not running; li apps lists the running ones")


@dataclass
class _Run:
    """One helper process."""

    proc: asyncio.subprocess.Process
    errors: list[str]
    watcher: asyncio.Task[None]


class HelperSource:
    """Runs the helper and restarts it after it stops; each run continues the session
    timeline from the session clock, so lost time shows as a gap in the positions."""

    name: str
    args: list[str]
    permission: str  # as `permission_help` calls it
    denied: str

    def __init__(
        self,
        helper: Path,
        timeline: SessionClock,
        status: Callable[[str], None],
        restart_delay_s: float = RESTART_DELAY_S,
    ) -> None:
        self.helper = helper
        self.timeline = timeline
        self.status = status
        self.restart_delay_s = restart_delay_s
        self._stopped = False
        self._proc: asyncio.subprocess.Process | None = None

    def stop(self) -> None:
        self._stopped = True
        if self._proc and self._proc.returncode is None:
            self._proc.terminate()

    # What the sources do differently ---------------------------------------------------------

    def _line(self, line: str) -> None:
        """A status line of the helper that is no error."""

    def _captured(self, frame: Frame) -> None:
        pass

    def _failed(self, failed: int, reason: str) -> None:
        """The helper stopped, `failed` times in a row without any audio."""
        raise NotImplementedError

    def _forbidden(self, message: str) -> None:
        """The permission is missing; the source ends after this."""
        raise NotImplementedError

    # The process -----------------------------------------------------------------------------

    async def _watch(self, stream: asyncio.StreamReader, errors: list[str]) -> None:
        async for raw in stream:
            line = raw.decode(errors="replace").strip()
            if line.startswith("error"):
                errors.append(line)
            else:
                self._line(line)

    async def _start(self) -> _Run:
        proc = await asyncio.create_subprocess_exec(
            str(self.helper),
            *self.args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        assert proc.stdout is not None and proc.stderr is not None
        self._proc = proc
        errors: list[str] = []
        return _Run(proc, errors, asyncio.create_task(self._watch(proc.stderr, errors)))

    async def frames(self) -> AsyncIterator[Frame]:
        failed = 0
        self.timeline.now_ms()  # the session starts now, whenever the first audio comes
        while not self._stopped:
            run = await self._start()
            chunker: Chunker | None = None
            try:
                assert run.proc.stdout is not None
                while chunk := await run.proc.stdout.read(FRAME_BYTES):
                    if chunker is None:  # a device may need a second to start
                        lasts_ms = len(chunk) // BYTES_PER_SAMPLE * 1000 // SAMPLE_RATE
                        chunker = Chunker(self.name, max(0, self.timeline.now_ms() - lasts_ms))
                    for frame in chunker.add(chunk):
                        self._captured(frame)
                        yield frame
                for frame in chunker.rest() if chunker else ():
                    yield frame
                code = await run.proc.wait()
                await run.watcher
            finally:
                if run.proc.returncode is None:
                    run.proc.terminate()
                    await run.proc.wait()
                run.watcher.cancel()
            if self._stopped:
                return
            if code == EXIT_PERMISSION or any("permission" in e for e in run.errors):
                self._forbidden(f"{self.denied}: {permission_help(self.permission)}")
                return
            failed = 0 if chunker else failed + 1
            reason = REASONS.get(code) or (run.errors[-1] if run.errors else f"exit code {code}")
            self._failed(failed, reason)
            await asyncio.sleep(self.restart_delay_s)


class TapSource(HelperSource):
    """What the Mac or one application plays. The session cannot do without it."""

    permission = "system-audio"
    denied = "system audio recording is not allowed"

    def __init__(
        self,
        helper: Path,
        timeline: SessionClock,
        status: Callable[[str], None],
        app: tuple[str, str] | None = None,  # (bundle identifier, name); None: system audio
        restart_delay_s: float = RESTART_DELAY_S,
        silence_s: float = SILENCE_WARNING_S,
    ) -> None:
        super().__init__(helper, timeline, status, restart_delay_s)
        self.app = app
        self.name = "app" if app else "system"
        self.args = ["--app", app[0]] if app else []
        self.silence_s = silence_s
        self._heard = self._warned = False
        self._silent_ms = 0

    def _line(self, line: str) -> None:
        if line.startswith("waiting") and self.app:
            self.status(f"{self.name}: waiting for {self.app[1]} to play audio")

    def _captured(self, frame: Frame) -> None:
        if self._heard:
            return
        self._silent_ms += frame.end_ms - frame.position_ms
        if frame.pcm.strip(b"\0"):
            self._heard = True
            if self._warned:
                self.status(f"{self.name}: receives audio now")
        elif self._silent_ms >= self.silence_s * 1000 and not self._warned:
            self._warned = True
            self.status(
                f"{self.name}: no audio received for {self.silence_s:g} s; "
                f"if something is playing, {permission_help('system-audio')}"
            )

    def _forbidden(self, message: str) -> None:
        raise AudioError(message)

    def _failed(self, failed: int, reason: str) -> None:
        if failed >= MAX_FAILED_STARTS:
            raise AudioError(f"the capture helper keeps stopping: {reason}")
        self.status(f"{self.name}: capture stopped ({reason}); restarting")
