"""Translation through an OpenAI-compatible chat completions server (Ollama, vLLM)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import urllib.request
from collections.abc import Mapping, Sequence
from typing import Any

from live_interpreter.engine.ports import SegmentPair

SYSTEM_PROMPT = (
    "You translate live English meeting captions into Vietnamese. "
    "Translate the user's English text into natural, fluent Vietnamese. "
    "Keep numbers, dates, amounts, people's names, product names and technical terms exactly. "
    "Do not add, explain or leave out anything. "
    "The text may continue a sentence from the previous messages; translate only the new text "
    "and never repeat earlier translations. "
    "Reply with the Vietnamese translation only."
)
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


class OpenAITranslator:
    def __init__(self, options: Mapping[str, Any]) -> None:
        self.url = options["base_url"].rstrip("/") + "/chat/completions"
        self.model = options["model"]
        self.timeout_s = options.get("timeout_ms", 3000) / 1000
        key_env = options.get("api_key_env")
        self.api_key = os.environ.get(key_env) if key_env else None

    def request(self, text: str, context: Sequence[SegmentPair]) -> dict[str, Any]:
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        for pair in context:
            messages.append({"role": "user", "content": pair.source})
            messages.append({"role": "assistant", "content": pair.target})
        messages.append({"role": "user", "content": text})
        return {
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": MIN_TOKENS + TOKENS_PER_WORD * len(text.split()),
            "stream": False,
        }

    def _post(self, body: dict[str, Any]) -> str:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(self.url, json.dumps(body).encode(), headers)
        with _opener.open(request, timeout=self.timeout_s) as response:
            answer = json.loads(response.read())
        text = clean(answer["choices"][0]["message"]["content"] or "")
        if not text:
            raise ValueError("empty translation")
        return text

    async def translate(self, text: str, context: Sequence[SegmentPair]) -> str:
        body = self.request(text, context)
        # The thread may outlive the time limit by the socket timeout; the queue moves on.
        return await asyncio.wait_for(asyncio.to_thread(self._post, body), self.timeout_s)


def load_translator(options: Mapping[str, Any]) -> OpenAITranslator:
    return OpenAITranslator(options)
