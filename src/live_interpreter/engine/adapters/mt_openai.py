"""Translation through an OpenAI-compatible chat completions server (Ollama, vLLM)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping, Sequence
from email.message import Message
from typing import Any

from live_interpreter.engine.ports import FINISH_S, OnText, SegmentPair, TranslatorUnavailable

# In English: you are a live interpreter; the input is recognised speech. Say what the speaker
# means in everyday Vietnamese, understood at one read. Not word by word: reorder, translate
# idioms and phrasal verbs by meaning. Drop fillers and false starts, but keep every point, fact
# and negation; add nothing. Keep numbers, dates, amounts, names and products. Leave technical
# terms in English unless Vietnamese has an exact and common word for them.
# New text may continue the previous sentence: translate only the new text. Reply with the
# translation only. Written in Vietnamese because the answers then follow English wording less.
SYSTEM_PROMPT = (
    "Bạn là phiên dịch viên trực tiếp từ tiếng Anh sang tiếng Việt. "
    "Đầu vào là lời nói được nhận dạng tự động. "
    "Hãy nói lại đúng ý người nói bằng tiếng Việt tự nhiên, như người Việt nói chuyện hằng ngày, "
    "để người xem đọc một lần là hiểu. "
    "Không dịch từng chữ: đổi trật tự câu khi cần, dịch thành ngữ và cụm động từ theo nghĩa. "
    "Bỏ từ đệm (uh, um, well, you know, sort of) và chỗ nói vấp, nhưng giữ đủ mọi ý, "
    "mọi thông tin và mọi ý phủ định; không thêm gì. "
    "Giữ nguyên con số, ngày tháng, số tiền, tên người và tên sản phẩm. "
    "Thuật ngữ chuyên ngành thì để nguyên tiếng Anh, trừ khi tiếng Việt có từ tương ứng "
    "chính xác và quen dùng. "
    "Đoạn mới có thể nối tiếp câu trước; chỉ dịch đoạn mới, không lặp lại phần đã dịch. "
    "Chỉ trả lời bằng bản dịch tiếng Việt."
)
CHECK_TIMEOUT_S = 2
LOAD_TIMEOUT_S = 120  # loading a model into a busy Mac's memory can take tens of seconds
PULL_TIMEOUT_S = 60  # between two progress lines of a model download
START_HINT = "start the LLM server (on the Mac, open Ollama or run ollama serve)"
TOKENS_PER_WORD = 4  # Vietnamese needs more tokens than English; anything far longer is invented
MIN_TOKENS = 32
_PREAMBLE = re.compile(
    r"^\s*(?:here is the translation|translation|vietnamese|bản dịch|dịch)\s*[:：]\s*", re.I
)
_QUOTES = "\"'“”‘’«»「」"

# The LLM server is local or reached through a tunnel; never through a proxy.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def clean(answer: str) -> str:
    """The translation without preamble, surrounding quotes or notes after a blank line."""
    text = answer.strip().split("\n\n")[0]
    text = _PREAMBLE.sub("", text).strip()
    if len(text) >= 2 and text[0] in _QUOTES and text[-1] in _QUOTES:
        text = text[1:-1].strip()
    return text


def _complete_words(answer: str) -> str:
    """The part of an unfinished answer that can be shown: whole words, and nothing yet when it
    starts with a quote, because `clean` may remove that."""
    text = clean(answer[: max(answer.rfind(" "), answer.rfind("\n")) + 1])
    return "" if text[:1] in _QUOTES else text


def _auth(options: Mapping[str, Any]) -> dict[str, str]:
    key_env = options.get("api_key_env")
    key = os.environ.get(key_env) if key_env else None
    return {"Authorization": f"Bearer {key}"} if key else {}


def served_models(options: Mapping[str, Any]) -> list[str] | None:
    """Models the server offers; None when it does not answer."""
    url = options["base_url"].rstrip("/") + "/models"
    try:
        request = urllib.request.Request(url, headers=_auth(options))
        with _opener.open(request, timeout=CHECK_TIMEOUT_S) as response:
            return [model["id"] for model in json.loads(response.read())["data"]]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def problem(options: Mapping[str, Any]) -> tuple[str, str | None] | None:
    """What keeps translation from working, with a fix (None: run li setup); None when ready."""
    models = served_models(options)
    if models is None:
        return f"the LLM server at {options['base_url']} does not answer", START_HINT
    if options["model"] not in models:
        return f"{options['model']} is not on the LLM server", None
    return None


def install(options: Mapping[str, Any]) -> None:
    """Pull the model into an Ollama server; other servers must already serve it."""
    models = served_models(options)
    model = options["model"]
    if models is None:
        raise RuntimeError(f"the LLM server at {options['base_url']} does not answer; {START_HINT}")
    if model in models:
        return
    root = options["base_url"].rstrip("/").removesuffix("/v1")
    body = json.dumps({"model": model, "stream": True}).encode()
    request = urllib.request.Request(root + "/api/pull", body, {"Content-Type": "application/json"})
    try:
        with _opener.open(request, timeout=PULL_TIMEOUT_S) as response:
            status = ""
            for line in response:
                progress = json.loads(line)
                if "error" in progress:
                    raise RuntimeError("model download failed; check the LLM server")
                if progress.get("status", status) != status:
                    status = progress["status"]
                    print("pulling model", file=sys.stderr)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"{model} is not on the LLM server, which cannot pull it ({exc.code}); load it there"
        ) from exc


class OpenAITranslator:
    def __init__(self, options: Mapping[str, Any]) -> None:
        self.options = options
        self.base_url = options["base_url"].rstrip("/")
        self.model = options["model"]
        self.timeout_s = options.get("timeout_ms", 3000) / 1000
        self._loading = threading.Lock()

    def request(self, text: str, context: Sequence[SegmentPair]) -> dict[str, Any]:
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        for pair in context:
            messages.append({"role": "user", "content": pair.source})
            messages.append({"role": "assistant", "content": pair.target})
        messages.append({"role": "user", "content": text})
        return self._body(messages, MIN_TOKENS + TOKENS_PER_WORD * len(text.split()))

    def _body(self, messages: list[dict[str, str]], max_tokens: int) -> dict[str, Any]:
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": max_tokens,
            "stream": True,
        }
        # Reasoning models spend the token limit thinking and answer nothing; "none" turns it
        # off on servers that support it (Ollama). Models without reasoning reject the field.
        if effort := self.options.get("reasoning_effort"):
            body["reasoning_effort"] = effort
        return body

    def load(self) -> None:
        """Have the server load the model, in the background, unless that is already running.

        Ollama loads a model on its first request and unloads it when idle, and it drops a load
        when the request is cut off; a request cut off by the time limit would never load it.

        The request is only the system prompt, which all translations start with: Ollama can reuse
        a prompt only from where an earlier one ended, so this saves about 0.25 s on each.
        """
        if self._loading.acquire(blocking=False):
            threading.Thread(target=self._load, daemon=True).start()

    def _load(self) -> None:
        try:
            system = [{"role": "system", "content": SYSTEM_PROMPT}]
            self._post(self._body(system, 1), LOAD_TIMEOUT_S)
        except Exception:
            pass  # the next translation reports the failure
        finally:
            self._loading.release()

    def _post(
        self, body: dict[str, Any], timeout_s: float, show: Callable[[str], object] | None = None
    ) -> str:
        """The whole answer; `show` gets the words of it as they arrive."""
        deadline = time.monotonic() + timeout_s
        headers = {"Content-Type": "application/json", **_auth(self.options)}
        url = self.base_url + "/chat/completions"
        request = urllib.request.Request(url, json.dumps(body).encode(), headers)
        try:
            with _opener.open(request, timeout=timeout_s) as response:
                text = self._read(response, deadline, show)
        except urllib.error.HTTPError as exc:
            raise urllib.error.HTTPError(
                "", exc.code, "translation request failed", Message(), None
            ) from None
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, TimeoutError):
                raise TimeoutError from None
            raise TranslatorUnavailable("translation server connection failed") from None
        except ConnectionError:
            raise TranslatorUnavailable("translation server connection failed") from None
        if not text:
            raise ValueError("empty translation")
        return text

    @staticmethod
    def _read(
        response: Iterable[bytes], deadline: float, show: Callable[[str], object] | None
    ) -> str:
        """Read the server-sent events of one answer."""
        answer = shown = ""
        for line in response:
            if time.monotonic() > deadline:  # the socket timeout is only between two pieces
                raise TimeoutError
            if not line.startswith(b"data:"):
                continue
            data = line.removeprefix(b"data:").strip()
            if data == b"[DONE]":
                return clean(answer)
            for choice in json.loads(data)["choices"]:
                answer += choice["delta"].get("content") or ""
            text = _complete_words(answer)
            if show and len(text) > len(shown) and text.startswith(shown):
                if not shown:
                    deadline += FINISH_S
                show(text[len(shown) :])
                shown = text
        raise ConnectionError("the answer was cut off")

    def _translate(self, body: dict[str, Any], show: Callable[[str], object] | None) -> str:
        try:
            return self._post(body, self.timeout_s, show)
        except TimeoutError:
            self.load()  # the model may have been unloaded
            raise

    async def translate(
        self, text: str, context: Sequence[SegmentPair], on_text: OnText | None = None
    ) -> str:
        loop = asyncio.get_running_loop()

        def show(words: str) -> None:
            assert on_text is not None
            asyncio.run_coroutine_threadsafe(on_text(words), loop)

        # The queue enforces the time limit; the deadline in `_post` ends a stalled thread.
        body = self.request(text, context)
        return await asyncio.to_thread(self._translate, body, show if on_text else None)

    async def available(self) -> bool:
        """Whether the server answers and has the model; if so, the model is loaded too."""
        ok = await asyncio.to_thread(problem, self.options) is None
        if ok:
            self.load()
        return ok


def load_translator(options: Mapping[str, Any]) -> OpenAITranslator:
    return OpenAITranslator(options)
