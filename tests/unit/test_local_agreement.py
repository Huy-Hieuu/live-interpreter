from collections.abc import Iterator

import numpy as np

from live_interpreter.engine.pipeline.local_agreement import LocalAgreementTranscriber
from live_interpreter.engine.ports import FloatAudio, Hypothesis, Word

STEP = np.zeros(16_000, dtype=np.float32)  # 1 s


def words(*specs: tuple[str, int, int]) -> list[Word]:
    return [Word(*spec) for spec in specs]


def scripted(*outputs: list[Word]):
    calls: list[str] = []
    replies: Iterator[list[Word]] = iter(outputs)

    def decode(audio: FloatAudio, prompt: str) -> list[Word]:
        calls.append(prompt)
        return next(replies)

    return decode, calls


def texts(hypothesis: Hypothesis) -> list[str]:
    return [w.text for w in hypothesis.confirmed]


def test_two_agreeing_decodes_confirm_and_confirmed_words_never_change() -> None:
    decode, prompts = scripted(
        words(("Hello", 0, 300), ("world", 300, 600)),
        words(("Hello", 0, 300), ("world,", 300, 650), ("again", 650, 900)),
        words(("Hullo", 0, 300), ("world", 300, 650), ("again", 650, 900), ("today.", 900, 1200)),
    )
    transcriber = LocalAgreementTranscriber(decode, step_ms=1000)
    transcriber.push(STEP)
    first = transcriber.poll()
    assert not first.confirmed and [w.text for w in first.tentative] == ["Hello", "world"]
    transcriber.push(STEP)
    second = transcriber.poll()
    assert texts(second) == ["Hello", "world,"]
    assert [w.text for w in second.tentative] == ["again"]
    assert second.settled_ms == 650
    transcriber.push(STEP)
    third = transcriber.poll()
    assert texts(third) == ["again"]  # the revised first word is ignored
    assert [w.text for w in third.tentative] == ["today."]
    assert prompts == ["", "", "Hello world,"]
    assert texts(transcriber.end_utterance()) == ["today."]


def test_a_confirmed_word_shifted_past_the_boundary_is_not_repeated() -> None:
    # Parakeet moved the confirmed "of" (680-760) to 760-1000 in the next decode.
    decode, _ = scripted(
        words(("sort", 500, 680), ("of", 680, 760)),
        words(("sort", 500, 680), ("of", 680, 760), ("shell.", 800, 1900)),
        words(("sort", 500, 760), ("of", 760, 1000), ("shell.", 1000, 1900)),
    )
    transcriber = LocalAgreementTranscriber(decode, step_ms=1000)
    transcriber.push(STEP)
    transcriber.poll()
    transcriber.push(STEP)
    assert texts(transcriber.poll()) == ["sort", "of"]
    transcriber.push(STEP)
    assert texts(transcriber.poll()) == ["shell."]
    assert texts(transcriber.end_utterance()) == []


def test_known_hallucinations_and_symbols_are_dropped() -> None:
    noise = words(
        ("Thank", 0, 100),
        ("you", 100, 200),
        ("for", 200, 300),
        ("watching.", 300, 400),
        ("♪", 400, 500),
        ("Real", 500, 600),
    )
    transcriber = LocalAgreementTranscriber(scripted(noise, noise)[0], step_ms=1000)
    transcriber.push(STEP)
    transcriber.poll()
    transcriber.push(STEP)
    assert texts(transcriber.poll()) == ["Real"]


def test_window_stays_bounded_without_losing_or_repeating_words() -> None:
    block = 8000  # one word per 500 ms
    largest = 0

    def decode(audio: FloatAudio, prompt: str) -> list[Word]:
        nonlocal largest
        largest = max(largest, len(audio))
        found = []
        for start in range(0, len(audio), block):
            index = round(float(audio[start]) * 100_000) - 1
            found.append(Word(f"w{index}", start // 16, min(len(audio), start + block) // 16))
        return found

    transcriber = LocalAgreementTranscriber(decode, step_ms=1000)
    confirmed: list[str] = []
    for word in range(7200):  # one simulated hour
        audio = np.full(block, (word + 1) / 100_000, dtype=np.float32)
        for chunk in np.split(audio, 5):
            transcriber.push(chunk)
            confirmed += texts(transcriber.poll())
            assert transcriber.window_ms() < 15_000
    confirmed += texts(transcriber.end_utterance())
    assert largest < 15 * 16_000
    assert confirmed == [f"w{i}" for i in range(7200)]


def test_a_pause_shows_all_words_and_changes_nothing_that_is_confirmed() -> None:
    first = words(("I", 0, 100), ("think", 100, 900))
    at_pause = words(("I", 0, 100), ("think", 100, 900), ("that.", 900, 1300))
    later = words(("I", 0, 100), ("think", 100, 900), ("that", 900, 1300), ("works.", 1600, 1950))
    half = STEP[:8000]

    def transcribe(*outputs: list[Word]) -> LocalAgreementTranscriber:
        decode, calls = scripted(*outputs)
        transcriber = LocalAgreementTranscriber(decode, step_ms=1000)
        transcriber.push(STEP)
        transcriber.push(half)
        return transcriber

    paused = transcribe(first, at_pause, later)
    paused.poll()
    assert [w.text for w in paused.pause().tentative] == ["I", "think", "that."]
    paused.push(half[:100])  # the words stay visible until the next step
    assert [w.text for w in paused.poll().tentative] == ["I", "think", "that."]
    paused.push(half[100:])
    plain = transcribe(first, later)
    plain.push(half)
    # The full stop of the pause is not confirmed, and the steps come at the same time
    assert paused.poll() == plain.poll()

    ended = transcribe(first, at_pause)
    ended.pause()
    assert texts(ended.end_utterance()) == ["I", "think", "that."]  # without another decode
