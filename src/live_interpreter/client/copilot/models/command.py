"""A local command that speaks lines of JSON on standard input and output.

The messages are a small part of the `omp --mode rpc` dialect: `prompt`, `abort` and
`clear_context` go in; text deltas and `prompt_result` come out. One process serves all
requests, one at a time, so a request does not pay for the start of the program.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from .base import ModelError, ModelRequest, OnText

# One of these arguments is replaced when the command starts: by the instructions, or by the
# path of a private file that holds them. Other programs can read arguments, but not the file.
SYSTEM = "{system}"
SYSTEM_FILE = "{system_file}"
MAX_LINE = 64 << 20  # a frame repeats the text so far, so lines grow with the answer


class CommandModel:
    def __init__(
        self, command: Sequence[str], recipient: str | None, keep_history: bool = False
    ) -> None:
        if SYSTEM not in command and SYSTEM_FILE not in command:
            raise ValueError(f"the command needs an argument {SYSTEM_FILE} or {SYSTEM}")
        self.command = list(command)
        self.recipient = recipient
        self.keep_history = keep_history
        self.cost_usd = 0.0  # as reported by the command
        self._ids = itertools.count(1)
        self._lock = asyncio.Lock()
        self._proc: asyncio.subprocess.Process | None = None
        self._system: str | None = None
        self._open: str | None = None  # a request whose result has not been read yet
        self._cwd: TemporaryDirectory[str] | None = None

    async def warm_up(self, system: str) -> None:
        """Start the command, so the first request does not wait for it."""
        async with self._lock:
            await self._start(system)

    async def ask(self, request: ModelRequest, on_text: OnText | None = None) -> str:
        async with self._lock:
            await self._start(request.system)
            if self._open:  # cancelled earlier: its last frames come first
                await self._result(self._open, None)
            if not self.keep_history:
                await self._command("clear_context")
            self._open = self._send("prompt", message=request.prompt)
            try:
                return await self._result(self._open, on_text)
            except asyncio.CancelledError:
                with contextlib.suppress(ModelError):
                    self._send("abort")
                raise

    async def aclose(self) -> None:
        proc, self._proc = self._proc, None
        self._open = None
        if proc and proc.returncode is None:
            proc.terminate()
            await proc.wait()
        if self._cwd:
            self._cwd.cleanup()
            self._cwd = None

    async def _start(self, system: str) -> None:
        if self._proc and self._proc.returncode is None and self._system == system:
            return
        await self.aclose()
        self._cwd = TemporaryDirectory(prefix="li-copilot-")  # no project files to pick up
        file = Path(self._cwd.name) / "instructions.txt"
        if SYSTEM_FILE in self.command:
            file.write_text(system, encoding="utf-8")
        values = {SYSTEM: system, SYSTEM_FILE: str(file)}
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *(values.get(part, part) for part in self.command),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                cwd=self._cwd.name,
                limit=MAX_LINE,
            )
        except OSError as exc:
            await self.aclose()
            raise ModelError(f"cannot start {self.command[0]}: {exc.strerror}") from exc
        self._system = system
        # The answer to a harmless request shows that the command is ready.
        await self._command("clear_context")

    def _send(self, kind: str, **fields: str) -> str:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.stdin.is_closing():
            raise ModelError(f"{self.command[0]} is not running")
        request_id = str(next(self._ids))
        proc.stdin.write((json.dumps({"id": request_id, "type": kind, **fields}) + "\n").encode())
        return request_id

    async def _frame(self) -> dict[str, Any]:
        assert self._proc is not None and self._proc.stdout is not None
        line = await self._proc.stdout.readline()
        if not line:
            await self.aclose()
            raise ModelError(f"{self.command[0]} stopped")
        try:
            frame = json.loads(line)
        except ValueError:
            return {}  # a stray line of output is not part of the dialect
        return frame if isinstance(frame, dict) else {}

    async def _command(self, kind: str) -> None:
        request_id = self._send(kind)
        while True:
            frame = await self._frame()
            if frame.get("type") == "response" and frame.get("id") == request_id:
                if frame.get("success") is False:
                    raise ModelError(f"{self.command[0]} refused {kind}")
                return

    async def _result(self, request_id: str, on_text: OnText | None) -> str:
        """Read until the request has ended; its text."""
        parts: list[str] = []
        while True:
            frame = await self._frame()
            kind = frame.get("type")
            if kind == "message_update":
                event = frame.get("assistantMessageEvent") or {}
                if event.get("type") == "text_delta":
                    parts.append(event["delta"])
                    if on_text:
                        on_text(event["delta"])
            elif kind == "message_end":
                usage = frame.get("message", {}).get("usage") or {}
                self.cost_usd += (usage.get("cost") or {}).get("total") or 0.0
            elif frame.get("id") != request_id:
                continue
            elif kind == "response" and frame.get("success") is False:
                self._open = None
                raise ModelError(f"{self.command[0]} refused the request")
            elif kind == "prompt_result":
                self._open = None
                if frame.get("status") == "error":
                    status = (frame.get("error") or {}).get("httpStatus")
                    raise ModelError("the model failed" + (f" (HTTP {status})" if status else ""))
                return "".join(parts).strip()
