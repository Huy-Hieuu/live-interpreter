import asyncio
import time

import pytest
from support import LLMStub

from live_interpreter.engine.adapters.mt_openai import clean, load_translator
from live_interpreter.engine.pipeline.translation import TranslationBackend, TranslationQueue
from live_interpreter.engine.ports import SegmentPair
from live_interpreter.protocol import Translation

CONTEXT = [
    SegmentPair("We met on Monday.", "Chúng tôi gặp nhau vào thứ Hai."),
    SegmentPair("The budget is $5,000.", "Ngân sách là 5.000 đô la."),
]


def test_request_has_prompt_context_and_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STUB_KEY", "secret")
    with LLMStub() as stub:
        options = {
            "base_url": stub.url,
            "model": "m",
            "timeout_ms": 2000,
            "api_key_env": "STUB_KEY",
        }
        translator = load_translator(options)
        result = asyncio.run(translator.translate("It ships in May.", CONTEXT))
    assert result == "vi It ships in May."
    (body,) = stub.requests
    assert body["model"] == "m" and body["temperature"] == 0 and body["stream"] is False
    assert 0 < body["max_tokens"] <= 64
    assert body["messages"][0]["role"] == "system"
    assert body["messages"][-5:] == [
        {"role": "user", "content": "We met on Monday."},
        {"role": "assistant", "content": "Chúng tôi gặp nhau vào thứ Hai."},
        {"role": "user", "content": "The budget is $5,000."},
        {"role": "assistant", "content": "Ngân sách là 5.000 đô la."},
        {"role": "user", "content": "It ships in May."},
    ]
    assert stub.headers[0]["Authorization"] == "Bearer secret"
    assert "reasoning_effort" not in body


def test_reasoning_effort_is_sent_when_configured() -> None:
    with LLMStub() as stub:
        options = {"base_url": stub.url, "model": "m", "reasoning_effort": "none"}
        asyncio.run(load_translator(options).translate("Okay.", []))
    assert stub.requests[0]["reasoning_effort"] == "none"


def test_a_timed_out_request_loads_the_model_in_the_background() -> None:
    # Ollama drops a model load when the request is cut off, so the loader must outlive it.
    with LLMStub(mode="stall") as stub:
        translator = load_translator({"base_url": stub.url, "model": "m", "timeout_ms": 200})
        for _ in range(2):
            with pytest.raises(TimeoutError):
                asyncio.run(translator.translate("It ships in May.", []))
        deadline = time.monotonic() + 2
        # The first load stalls, so the second timeout must not start another one.
        while len(stub.requests) < 3 and time.monotonic() < deadline:
            time.sleep(0.01)
        stub.release.set()
    loads = [r["messages"] for r in stub.requests if r["messages"][-1]["role"] != "user"]
    translations = [r["messages"] for r in stub.requests if r["messages"][-1]["role"] == "user"]
    assert len(loads) == 1 and len(translations) == 2
    # The load is the common start of every translation, so the server can reuse it.
    assert all(messages[:-1] == loads[0] for messages in translations)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("“Xin chào.”", "Xin chào."),
        ("Bản dịch: Xin chào.", "Xin chào."),
        ('Translation: "Xin chào."\n\nNote: a greeting.', "Xin chào."),
        ("  Xin chào.  ", "Xin chào."),
    ],
)
def test_clean_removes_quotes_preambles_and_notes(answer: str, expected: str) -> None:
    assert clean(answer) == expected


@pytest.mark.parametrize("mode", ["stall", "error", "empty"])
def test_failures_become_failed_translations(mode: str) -> None:
    async def translate(url: str) -> list[Translation]:
        sent: list[Translation] = []

        async def send(msg: Translation) -> None:
            sent.append(msg)

        translator = load_translator({"base_url": url, "model": "m", "timeout_ms": 300})
        backend = TranslationBackend(translator, 0.3)
        backend.available = True  # exercise the request path, not the availability check
        queue = TranslationQueue(backend, send, [])
        queue.put(1, "Hello.")
        await queue.finish(5)
        return sent

    with LLMStub(mode=mode) as stub:
        started = time.monotonic()
        (event,) = asyncio.run(translate(stub.url))
        elapsed = time.monotonic() - started
    assert event.seg == 1 and event.text is None and event.error
    assert elapsed < 2
