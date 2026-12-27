"""A local command that passes requests on to a provider, many at the same time.

It speaks lines of JSON as `omp auth-gateway stdio` does: `{"id", "path", "body"}` goes in and
`{"id", "status", "body"}` comes out, in the order the answers arrive. An answer comes as a whole,
so this suits many short texts, such as the translation of a sentence that is still being spoken.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
from collections.abc import Sequence
from typing import Any

from .base import ModelError, ModelRequest, OnText

START_S = 10.0
MAX_LINE = 1 << 20


class RelayModel:
    def __init__(self, command: Sequence[str], model: str, recipient: str | None) -> None:
        self.command = list(command)
        self.model = model
        self.recipient = recipient
        self._ids = itertools.count(1)
        self._waiting: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task[None] | None = None
        self._starting = asyncio.Lock()

    async def warm_up(self, system: str) -> None:
        async with self._starting:
            if self._proc and self._proc.returncode is None:
                return
            await self.aclose()
            try:
                self._proc = await asyncio.create_subprocess_exec(
                    *self.command,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    limit=MAX_LINE,
                )
            except OSError as exc:
                raise ModelError(f"cannot start {self.command[0]}: {exc.strerror}") from exc
            assert self._proc.stdout is not None
            try:
                async with asyncio.timeout(START_S):
                    ready = await self._proc.stdout.readline()
            except TimeoutError:
                ready = b""
            if b'"ready"' not in ready:
                await self.aclose()
                raise ModelError(f"{self.command[0]} did not start")
            self._reader = asyncio.create_task(self._read(self._proc.stdout))

    async def ask(self, request: ModelRequest, on_text: OnText | None = None) -> str:
        await self.warm_up(request.system)
        assert self._proc is not None and self._proc.stdin is not None
        number = next(self._ids)
        body = {
            "model": self.model,
            "max_tokens": request.max_tokens,
            "system": request.system,
            "messages": [{"role": "user", "content": request.prompt}],
        }
        answer = self._waiting[number] = asyncio.get_running_loop().create_future()
        line = json.dumps({"id": number, "path": "/v1/messages", "body": body})
        self._proc.stdin.write(line.encode() + b"\n")
        try:
            frame = await answer
        finally:
            self._waiting.pop(number, None)
        if frame.get("status") != 200:
            raise ModelError(f"the model failed (HTTP {frame.get('status')})")
        parts = frame.get("body", {}).get("content", [])
        text = "".join(part.get("text", "") for part in parts).strip()
        if on_text:
            on_text(text)
        return text

    async def _read(self, output: asyncio.StreamReader) -> None:
        while line := await output.readline():
            with contextlib.suppress(ValueError, AttributeError):
                frame = json.loads(line)
                answer = self._waiting.get(frame.get("id"))
                if answer and not answer.done():
                    answer.set_result(frame)
        for answer in self._waiting.values():
            if not answer.done():
                answer.set_exception(ModelError(f"{self.command[0]} stopped"))

    async def aclose(self) -> None:
        proc, self._proc = self._proc, None
        if self._reader:
            self._reader.cancel()
            self._reader = None
        if proc and proc.returncode is None:
            proc.terminate()
            await proc.wait()
