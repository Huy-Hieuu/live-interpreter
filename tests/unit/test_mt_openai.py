import asyncio
import json
import time
from collections.abc import Iterator, Sequence
from types import SimpleNamespace

import pytest
from support import LLMStub, VirtualLoop

from live_interpreter.engine.adapters import mt_openai
from live_interpreter.engine.adapters.mt_openai import OpenAITranslator, clean, load_translator
from live_interpreter.engine.pipeline import translation
from live_interpreter.engine.pipeline.translation import TranslationBackend, TranslationQueue
from live_interpreter.engine.ports import OnText, SegmentPair
from live_interpreter.protocol import Translation, TranslationDelta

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
    assert body["model"] == "m" and body["temperature"] == 0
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


def test_model_is_kept_loaded_while_nobody_speaks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(translation, "KEEP_LOADED_S", 0.05)

    async def silent_stream(url: str) -> None:
        async def send(msg: Translation | TranslationDelta) -> None:
            raise AssertionError(msg)

        translator = load_translator({"base_url": url, "model": "stub", "timeout_ms": 300})
        queue = TranslationQueue(TranslationBackend(translator, 0.3), send, [])
        await asyncio.sleep(0.5)
        await queue.finish(5)

    with LLMStub() as stub:
        asyncio.run(silent_stream(stub.url))
    assert len(stub.requests) > 2
    assert all(r["messages"][-1]["role"] == "system" for r in stub.requests)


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


def test_words_are_shown_as_they_arrive() -> None:
    def words(pieces: list[str]) -> tuple[list[str], str]:
        shown: list[str] = []
        lines = [
            f"data: {json.dumps({'choices': [{'delta': {'content': piece}}]})}\n".encode()
            for piece in pieces
        ]
        text = OpenAITranslator._read(
            [*lines, b"\n", b"data: [DONE]\n"], time.monotonic() + 5, shown.append
        )
        return shown, text

    assert words(["Xin", " ch", "ào", " mọi", " người."]) == (
        ["Xin", " chào", " mọi"],
        "Xin chào mọi người.",
    )
    # A quote at the start may still be removed, so nothing is shown before the whole.
    assert words(["“Xin", " chào", " bạn.”"]) == ([], "Xin chào bạn.")
    assert words(["Xin chào \n\n", "Note: a", " greeting"]) == (["Xin chào"], "Xin chào")


WORD_S = 0.0625  # exact in binary, as are the sums below
BEGUN = [
    (6, None, 6 * WORD_S),  # begun in time, so it may finish after the limit of 0.25 s
    (60, "timeout", 1.25),  # 3.75 s of words, stopped one second after the limit
]


@pytest.mark.parametrize(("words", "error", "ends"), BEGUN)
def test_translation_that_has_begun_may_finish_within_the_hard_limit(
    words: int, error: str | None, ends: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    class WordByWord:
        async def translate(
            self, text: str, context: Sequence[SegmentPair], on_text: OnText | None = None
        ) -> str:
            assert on_text is not None
            for word in text.split():
                await on_text(word)
                await asyncio.sleep(WORD_S)
            return text

        async def available(self) -> bool:
            return True

    async def translate() -> tuple[Translation, float]:
        loop = asyncio.get_running_loop()
        clock = SimpleNamespace(monotonic=loop.time, perf_counter=loop.time)
        monkeypatch.setattr(translation, "time", clock)
        done: asyncio.Future[tuple[Translation, float]] = loop.create_future()

        async def send(msg: Translation | TranslationDelta) -> None:
            if isinstance(msg, Translation):
                done.set_result((msg, loop.time()))

        queue = TranslationQueue(TranslationBackend(WordByWord(), 0.25), send, [])
        queue.put(1, " ".join(["word"] * words))
        event, at = await done
        await queue.finish(5)
        return event, at

    with asyncio.Runner(loop_factory=VirtualLoop) as runner:
        event, at = runner.run(translate())
    assert (event.error, at) == (error, ends)


@pytest.mark.parametrize(("words", "error", "ends"), BEGUN)
def test_an_answer_that_has_begun_is_read_until_the_hard_limit(
    words: int, error: str | None, ends: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 0.0
    monkeypatch.setattr(mt_openai, "time", SimpleNamespace(monotonic=lambda: now))

    def answer() -> Iterator[bytes]:
        nonlocal now
        for _ in range(words):
            yield f"data: {json.dumps({'choices': [{'delta': {'content': 'word '}}]})}\n".encode()
            now += WORD_S
        yield b"data: [DONE]\n"

    def read() -> str:
        return OpenAITranslator._read(answer(), 0.25, lambda words: None)

    if error:
        with pytest.raises(TimeoutError):
            read()
        assert now == ends + WORD_S  # noticed with the first piece after the limit
    else:
        assert read().split() == ["word"] * words
        assert now == ends


def test_words_from_the_server_reach_the_event_loop_in_order() -> None:
    async def translate(url: str) -> tuple[list[str], str]:
        shown: list[str] = []

        async def on_text(words: str) -> None:
            shown.append(words)

        translator = load_translator({"base_url": url, "model": "stub", "timeout_ms": 30_000})
        return shown, await translator.translate("It ships in May.", [], on_text)

    with LLMStub() as stub:
        shown, text = asyncio.run(translate(stub.url))
    assert text == "vi It ships in May."
    assert shown and text.startswith("".join(shown))


@pytest.mark.parametrize("mode", ["stall", "error", "empty", "cut"])
def test_failures_become_failed_translations(mode: str) -> None:
    async def translate(url: str) -> list[Translation]:
        sent: list[Translation] = []

        async def send(msg: Translation | TranslationDelta) -> None:
            if isinstance(msg, Translation):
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
