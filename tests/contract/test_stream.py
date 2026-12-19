"""Partial, final, translation and stats events of one stream.

Speech uses synthetic tones for the fake engine or public samples for real models.
Assertions hold for any engine that honours the contract, not only the fake profile.
"""

import asyncio

from support import StreamResult, duration_ms, run_stream, sentences, silence, speech

from live_interpreter.protocol import Closed, Final, Partial, Stats, Translation

SENTENCE = speech()
SENTENCES, _ = sentences(3)
TIME_TOLERANCE_MS = 500


def stream(url: str, token: str | None, pcm: bytes, **kwargs: object) -> StreamResult:
    return asyncio.run(run_stream(url, pcm, token, **kwargs))  # type: ignore[arg-type]


def committed_values(result: StreamResult) -> list[int]:
    return [e.committed_ms for e in result.events if isinstance(e, Final | Stats)]


def test_partials_replace_and_keep_their_stable_prefix(url_token: tuple[str, str | None]) -> None:
    result = stream(*url_token, SENTENCES)
    finals = {f.seg: f for f in result.of(Final)}
    partials = result.of(Partial)
    assert finals and partials
    for seg, final in finals.items():
        of_seg = [p for p in partials if p.seg == seg]
        assert len(of_seg) >= 2, f"segment {seg} had {len(of_seg)} partials"
        texts = [p.text for p in of_seg] + [final.text]
        for i, partial in enumerate(of_seg):
            prefix = partial.text[: partial.stable]
            assert all(t.startswith(prefix) for t in texts[i:]), (seg, prefix)
        # every partial of a segment comes before its final
        assert result.events.index(of_seg[-1]) < result.events.index(final)


def test_one_final_per_segment_consecutive_and_ordered(url_token: tuple[str, str | None]) -> None:
    finals = stream(*url_token, SENTENCES).of(Final)
    assert [f.seg for f in finals] == list(range(1, len(finals) + 1))
    assert len(finals) >= 3
    for before, after in zip(finals, finals[1:], strict=False):
        assert after.start_ms >= before.end_ms
    assert all(f.text for f in finals)


def test_translation_follows_its_final_in_order(url_token: tuple[str, str | None]) -> None:
    result = stream(*url_token, SENTENCES)
    finals = result.of(Final)
    translations = result.of(Translation)
    assert [t.seg for t in translations] == [f.seg for f in finals]
    for final, translation in zip(finals, translations, strict=True):
        assert result.events.index(final) < result.events.index(translation)
        assert translation.text or translation.error


def test_no_translation_when_not_asked(url_token: tuple[str, str | None]) -> None:
    result = stream(*url_token, SENTENCES, translate=False)
    assert result.of(Final) and not result.of(Translation)


def test_timestamps_use_the_offset(url_token: tuple[str, str | None]) -> None:
    result = stream(*url_token, silence(5) + SENTENCE + silence(1), offset_ms=600_000)
    finals = result.of(Final)
    assert abs(finals[0].start_ms - 605_000) <= TIME_TOLERANCE_MS
    assert abs(finals[-1].end_ms - (605_000 + duration_ms(SENTENCE))) <= TIME_TOLERANCE_MS


def test_faster_than_real_time_input_keeps_audio_time(url_token: tuple[str, str | None]) -> None:
    pcm, times = sentences(15)  # sent in a fraction of its duration
    result = stream(*url_token, pcm, chunk_ms=500, timeout=120)
    finals = result.of(Final)
    assert result.sent_at - result.times[0] < duration_ms(pcm) / 2000
    assert finals[0].start_ms <= TIME_TOLERANCE_MS
    assert abs(finals[-1].end_ms - times[-1][1]) <= TIME_TOLERANCE_MS
    final_stats = result.of(Stats)[-1]
    assert final_stats.received_ms == duration_ms(pcm)


def test_committed_position_never_decreases_and_follows_finals(
    url_token: tuple[str, str | None],
) -> None:
    result = stream(*url_token, SENTENCES + silence(30))
    committed = committed_values(result)
    assert committed == sorted(committed)
    for final in result.of(Final):
        assert final.committed_ms >= final.end_ms
    # after 30 s of silence everything is committed
    assert result.of(Stats)[-1].committed_ms >= duration_ms(SENTENCES) + 29_000


def test_a_final_does_not_commit_audio_from_a_later_final(
    url_token: tuple[str, str | None],
) -> None:
    finals = stream(*url_token, SENTENCES, chunk_ms=1500).of(Final)
    assert len(finals) >= 2
    assert all(a.committed_ms <= b.start_ms for a, b in zip(finals, finals[1:], strict=False))


def test_stats_every_5_seconds_during_silence(url_token: tuple[str, str | None]) -> None:
    result = stream(*url_token, silence(11), realtime=True)
    stats_times = [t for e, t in zip(result.events, result.times, strict=True) if type(e) is Stats]
    assert len(stats_times) >= 2
    intervals = [b - a for a, b in zip(stats_times, stats_times[1:], strict=False)]
    assert stats_times[0] - (result.sent_at - 11) <= 5.5
    assert all(i <= 5.5 for i in intervals)
    # the committed position advances through the silence while the stream is live
    live = result.of(Stats)[:-1]
    assert live[-1].committed_ms > live[0].committed_ms > 0


def test_stop_in_the_middle_of_a_sentence(url_token: tuple[str, str | None]) -> None:
    result = stream(*url_token, SENTENCE[: 2 * 16_000 * 2])  # no sentence end
    final = result.of(Final)[-1]
    translation = result.of(Translation)[-1]
    closed = result.events[-1]
    assert isinstance(closed, Closed) and closed.reason == "stopped"
    assert final.seg == translation.seg
    assert result.events.index(final) < result.events.index(translation) < len(result.events) - 1
    assert result.times[-1] - result.stop_at < 10


def test_equal_finals_for_20_ms_and_500_ms_chunks(url_token: tuple[str, str | None]) -> None:
    pcm = SENTENCES + speech(3)[: 3 * 16_000]
    small = [(f.start_ms, f.end_ms, f.text) for f in stream(*url_token, pcm, chunk_ms=20).of(Final)]
    large = [
        (f.start_ms, f.end_ms, f.text) for f in stream(*url_token, pcm, chunk_ms=500).of(Final)
    ]
    assert small == large
    assert len(small) >= 4
