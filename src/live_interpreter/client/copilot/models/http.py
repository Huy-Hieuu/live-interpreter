"""Text models behind HTTPS: the common chat interface and Anthropic's own.

Both need one streaming POST, so no vendor library is used. The connection stays open
between requests, because opening one costs a good part of the time a suggestion has.
"""

from __future__ import annotations

import asyncio
import contextlib
import http.client
import ipaddress
import json
import socket
import threading
from collections.abc import AsyncGenerator, Mapping
from typing import Any
from urllib.parse import urlsplit

from .base import ModelError, ModelRequest, OnText, SetupError

ANTHROPIC_URL = "https://api.anthropic.com"
OPENAI_HOST = "api.openai.com"
SOCKET_TIMEOUT_S = 30.0  # the caller has shorter limits; this one only ends a lost thread
# What a request needs beside the instructions and notes: the call so far, and the answer
REQUEST_TOKENS = 1800
CHARS_PER_TOKEN = 3.3
REASONS = {
    401: "the key was refused",
    403: "the key may not use this model",
    404: "the model or address was not found",
    429: "too many requests",
}


def is_loopback(host: str) -> bool:
    try:
        return host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class _Exchange:
    """One request on its own thread. `cancel` closes the connection, whatever it waits for."""

    def __init__(self, conn: http.client.HTTPConnection, reused: bool) -> None:
        self.conn = conn
        self.reused = reused
        self.cancelled = False
        self.sock = conn.sock  # kept here: the connection drops it when it will not be reused
        self.lines: asyncio.Queue[bytes | None | Exception] = asyncio.Queue()
        self._loop = asyncio.get_running_loop()

    def _put(self, item: bytes | None | Exception) -> None:
        with contextlib.suppress(RuntimeError):  # the loop has ended
            self._loop.call_soon_threadsafe(self.lines.put_nowait, item)

    def cancel(self) -> None:
        self.cancelled = True
        if self.sock:
            with contextlib.suppress(OSError):
                self.sock.shutdown(socket.SHUT_RDWR)

    def _open(self, path: str, body: bytes, headers: Mapping[str, str]) -> Any:
        if self.conn.sock is None:
            self.conn.connect()
        self.sock = self.conn.sock
        if self.cancelled:  # while connecting: nothing may be sent any more
            raise ConnectionAbortedError
        self.conn.request("POST", path, body, dict(headers))
        return self.conn.getresponse()

    def run(self, path: str, body: bytes, headers: Mapping[str, str]) -> None:
        try:
            try:
                response = self._open(path, body, headers)
            except (http.client.HTTPException, OSError):
                if not self.reused or self.cancelled:
                    raise
                self.conn.close()  # the server had closed the idle connection
                response = self._open(path, body, headers)
            if response.status != 200:
                # Never the body: a server may repeat the text of the call in it.
                reason = REASONS.get(response.status)
                text = f"HTTP {response.status}" + (f", {reason}" if reason else "")
                raise ModelError(f"the model failed ({text})")
            for line in response:
                self._put(line)
            self._put(None)
        except ModelError as exc:
            self.conn.close()
            self._put(exc)
        except (http.client.HTTPException, OSError, ValueError, AttributeError) as exc:
            self.conn.close()
            self._put(ModelError(f"cannot reach {self.conn.host} ({type(exc).__name__})"))


class _HttpModel:
    def __init__(self, base_url: str, model: str, key: str | None) -> None:
        url = urlsplit(base_url)
        if url.scheme not in ("http", "https") or not url.hostname:
            raise SetupError("base_url must start with https:// or http://")
        self.host = url.hostname
        self.local = is_loopback(self.host)
        if url.scheme == "http" and not self.local:
            raise SetupError("base_url must use https:// unless the server is on this Mac")
        self.recipient: str | None = None if self.local else self.host
        self.model = model
        self.key = key
        self._tls = url.scheme == "https"
        self._port = url.port
        self._path = url.path.rstrip("/")
        self._idle: http.client.HTTPConnection | None = None

    def _connection(self) -> http.client.HTTPConnection:
        kind = http.client.HTTPSConnection if self._tls else http.client.HTTPConnection
        return kind(self.host, self._port, timeout=SOCKET_TIMEOUT_S)

    async def _events(
        self, path: str, body: dict[str, Any], headers: Mapping[str, str]
    ) -> AsyncGenerator[dict[str, Any]]:
        """The JSON objects of an event stream."""
        conn, self._idle = self._idle, None
        exchange = _Exchange(conn or self._connection(), conn is not None)
        data = json.dumps(body).encode()
        headers = {"Content-Type": "application/json", **headers}
        threading.Thread(
            target=exchange.run, args=(self._path + path, data, headers), daemon=True
        ).start()
        complete = False
        try:
            while (item := await exchange.lines.get()) is not None:
                if isinstance(item, Exception):
                    raise item
                if not item.startswith(b"data:") or item[5:].strip() == b"[DONE]":
                    continue
                try:
                    event = json.loads(item[5:])
                except ValueError:
                    raise ModelError("the model sent an unreadable answer") from None
                if isinstance(event, dict):
                    yield event
            complete = True
        finally:
            if complete:
                self._idle = exchange.conn
            else:
                exchange.cancel()

    async def ask(self, request: ModelRequest, on_text: OnText | None = None) -> str:
        parts: list[str] = []
        async with contextlib.aclosing(self._answer(request)) as pieces:
            async for piece in pieces:
                parts.append(piece)
                if on_text:
                    on_text(piece)
        return "".join(parts).strip()

    def _answer(self, request: ModelRequest) -> AsyncGenerator[str]:
        raise NotImplementedError

    async def warm_up(self, system: str) -> None:
        """Open the connection; a model on this Mac also loads and reads the instructions."""
        if self.local:
            await self.ask(ModelRequest(system, "Reply with OK.", max_tokens=1))
        elif self._idle is None:
            conn = self._connection()
            try:
                await asyncio.to_thread(conn.connect)
            except OSError as exc:
                raise ModelError(f"cannot reach {self.host} ({type(exc).__name__})") from None
            self._idle = conn

    async def aclose(self) -> None:
        if self._idle:
            self._idle.close()
            self._idle = None


class OpenAIModel(_HttpModel):
    """Chat completions with streaming, as Ollama, vLLM and others offer them."""

    def __init__(
        self, base_url: str, model: str, key: str | None = None, reasoning_effort: str | None = None
    ) -> None:
        super().__init__(base_url, model, key)
        self.reasoning_effort = reasoning_effort

    async def warm_up(self, system: str) -> None:
        await super().warm_up(system)
        room = await asyncio.to_thread(self._context) if self.local else None
        if room and len(system) / CHARS_PER_TOKEN + REQUEST_TOKENS > room:
            raise SetupError(
                f"the notes are too long for {self.model}, which reads only {room} tokens here; "
                "start Ollama with OLLAMA_CONTEXT_LENGTH=16384"
            )

    def _context(self) -> int | None:
        """How much the loaded model reads at once, when the server is Ollama. It cuts what is
        longer without a word, and begins with the instructions."""
        conn = self._connection()
        try:
            conn.request("GET", "/api/ps")
            found = json.loads(conn.getresponse().read())["models"]
            return next(m["context_length"] for m in found if m["name"] == self.model)
        except (http.client.HTTPException, OSError, ValueError, LookupError, StopIteration):
            return None
        except TypeError:  # another server, with an answer in its own form
            return None
        finally:
            conn.close()

    async def _answer(self, request: ModelRequest) -> AsyncGenerator[str]:
        body: dict[str, Any] = {
            "model": self.model,
            "stream": True,
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.prompt},
            ],
        }
        if self.host == OPENAI_HOST:  # its newer models refuse the two settings below
            body["max_completion_tokens"] = request.max_tokens
        else:
            body |= {"max_tokens": request.max_tokens, "temperature": 0}
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        finished = False
        async with contextlib.aclosing(self._events("/chat/completions", body, headers)) as events:
            async for event in events:
                if "error" in event:
                    raise ModelError("the model stopped with an error")
                for choice in event.get("choices") or []:
                    finished = finished or bool(choice.get("finish_reason"))
                    if text := (choice.get("delta") or {}).get("content"):
                        yield text
        if not finished:
            raise ModelError("the answer broke off")


class AnthropicModel(_HttpModel):
    """Anthropic's messages interface with streaming; the instructions are cached there."""

    def __init__(self, model: str, key: str | None, base_url: str = ANTHROPIC_URL) -> None:
        super().__init__(base_url, model, key)
        if base_url.rstrip("/") == ANTHROPIC_URL:
            self.recipient: str | None = "Anthropic"

    async def _answer(self, request: ModelRequest) -> AsyncGenerator[str]:
        system = {
            "type": "text",
            "text": request.system,
            "cache_control": {"type": "ephemeral"},
        }
        body = {
            "model": self.model,
            "stream": True,
            "max_tokens": request.max_tokens,
            "system": [system],
            "messages": [{"role": "user", "content": request.prompt}],
        }
        headers = {"x-api-key": self.key or "", "anthropic-version": "2023-06-01"}
        finished = False
        async with contextlib.aclosing(self._events("/v1/messages", body, headers)) as events:
            async for event in events:
                if event.get("type") == "error":
                    raise ModelError("the model stopped with an error")
                if event.get("type") == "message_stop":
                    finished = True
                if text := (event.get("delta") or {}).get("text"):
                    yield text
        if not finished:
            raise ModelError("the answer broke off")
