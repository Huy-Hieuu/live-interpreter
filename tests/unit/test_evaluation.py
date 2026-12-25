import asyncio
import json
import signal
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import soundfile as sf
from support import LLMStub, running_engine, write_config

from live_interpreter.cli import main
from live_interpreter.client.ui.captions_window import Row
from live_interpreter.config import load_config
from live_interpreter.engine.ports import OnText, SegmentPair
from live_interpreter.eval.client import replay_through_client
from live_interpreter.eval.metrics import Received, Sent, Utterance, chrf, score, word_error_rate
from live_interpreter.eval.replay import NONSPEECH_S, PAUSE_S, layout, replay
from live_interpreter.eval.report import check
from live_interpreter.eval.screen import Frame, score_screen
from live_interpreter.eval.translation_cases import Case, missing_facts, repeats, run_case
from live_interpreter.protocol import SAMPLE_RATE, Activity, Final, Partial, Translation

UTTERANCES = [
    Utterance(1000, 4000, "One bomb exploded.", "Một quả bom đã phát nổ."),
    Utterance(6000, 9000, "Go home now.", "Về nhà ngay."),
]


def final(seg: int, start: int, end: int, text: str) -> Final:
    return Final(seg=seg, start_ms=start, end_ms=end, text=text, committed_ms=end)


def partial(seg: int, start: int, end: int, text: str) -> Partial:
    return Partial(seg=seg, start_ms=start, end_ms=end, text=text, stable=0)


def test_word_error_rate_uses_standard_english_normalisation() -> None:
    assert word_error_rate(["It's a well-known fact."], ["it is a well known fact"]) == 0
    assert word_error_rate(["one two three four"], ["one two tree four"]) == 0.25


def test_score_assigns_finals_to_known_utterances() -> None:
    sent = [Sent(end_ms, end_ms / 1000) for end_ms in range(100, 20_001, 100)]
    received = [
        Received(partial(1, 1100, 1500, "One"), 2.0),
        Received(final(1, 1200, 2600, "One bomb"), 3.5),
        Received(final(2, 2600, 4300, "exploded."), 5.0),  # split utterance, end off by 300
        Received(final(3, 11_000, 11_400, "you"), 11.6),  # nothing was said there
        Received(final(4, 6700, 9100, "Go home now."), 10.0),  # start off by 700
        Received(Activity(speaking=False, at_ms=2600), 3.0),  # a pause inside the utterance
        Received(Activity(speaking=False, at_ms=4100), 4.4),
        Received(Activity(speaking=True, at_ms=6000), 6.2),
        Received(Activity(speaking=False, at_ms=9000), 9.6),
    ]
    result = score(UTTERANCES, received, sent)
    assert result["wer"] == 0
    assert [d["hypothesis"] for d in result["details"]] == ["One bomb exploded.", "Go home now."]
    assert result["time_accuracy"] == 0.5
    assert result["nonspeech_segments"] == 1
    # first text: 1 s and 4 s after the speech start was sent; finals: 1 s after the speech end
    assert result["first_partial_ms"] == {"p50": 2500, "p95": 3850}
    assert result["final_ms"] == {"p50": 1000, "p95": 1000}
    assert result["pause_ms"] == {"p50": 500, "p95": 590}
    assert score(UTTERANCES, received, None)["final_ms"] is None
    assert result["chrf"] is None and result["translation_ms"] is None


def test_chrf_rewards_matching_translations() -> None:
    reference = ["Ngân sách năm nay là 5.000 đô la."]
    assert chrf(reference, reference) == 100
    close = chrf(reference, ["Ngân sách năm nay là 5.000 USD."])
    assert 50 < close < 100
    assert chrf(reference, ["Trời hôm nay đẹp."]) < 30


def test_score_joins_translations_per_utterance_and_times_them() -> None:
    sent = [Sent(end_ms, end_ms / 1000) for end_ms in range(100, 20_001, 100)]
    received = [
        Received(final(1, 1200, 2600, "One bomb"), 3.5),
        Received(final(2, 2600, 4000, "exploded."), 5.0),
        Received(Translation(seg=1, text="Một quả bom"), 4.0),
        Received(Translation(seg=2, text="đã phát nổ."), 6.5),
        Received(final(3, 6000, 9000, "Go home now."), 10.0),
        Received(Translation(seg=3, error="timeout"), 13.0),
    ]
    result = score(UTTERANCES, received, sent)
    assert [d["translation"] for d in result["details"]] == ["Một quả bom đã phát nổ.", ""]
    assert result["chrf"] == chrf(
        [u.vietnamese for u in UTTERANCES], ["Một quả bom đã phát nổ.", ""]
    )
    assert result["failed_translations"] == 1
    assert result["translation_ms"] == {"p50": 1000, "p95": 1450}
    assert score(UTTERANCES, received, None)["translation_ms"] is None


def test_score_times_captions_from_the_end_of_speech() -> None:
    sent = [Sent(end_ms, end_ms / 1000) for end_ms in range(100, 20_001, 100)]
    received = [
        Received(final(1, 1200, 2600, "One bomb"), 3.5),
        Received(final(2, 2600, 4000, "exploded."), 5.0),
        Received(final(3, 6000, 9000, "Go home now."), 10.0),
    ]
    # the first utterance is complete once its second caption shows, 2 s after its end
    result = score(UTTERANCES, received, sent, shown={1: 4.5, 2: 6.0, 3: 12.5})
    assert result["caption_ms"] == {"p50": 2750, "p95": 3425}
    assert score(UTTERANCES, received, sent, shown={1: 4.5, 3: 12.5})["caption_ms"] == {
        "p50": 3500,
        "p95": 3500,
    }
    assert score(UTTERANCES, received, sent)["caption_ms"] is None


def report(**fields: Any) -> dict[str, Any]:
    base = {
        "engine": {"profile": "mac"},
        "pace": "realtime",
        "wer": 0.06,
        "time_accuracy": 0.97,
        "nonspeech_segments": 0,
        "first_partial_ms": {"p50": 1800, "p95": 2600},
        "final_ms": {"p50": 1500, "p95": 3000},
        "pause_ms": {"p50": 450, "p95": 700},
    }
    return base | fields


def failures(found: dict[str, Any], baseline: dict[str, Any] | None = None) -> list[str]:
    return [c.name for c in check(found, baseline) if c.ok is False]


def test_check_passes_within_limits_and_baseline() -> None:
    assert failures(report(), report(wer=0.055)) == []


def test_check_reports_each_exceeded_limit() -> None:
    found = report(
        wer=0.11,
        time_accuracy=0.9,
        nonspeech_segments=2,
        final_ms={"p50": 2100, "p95": 4100},
    )
    assert failures(found) == [
        "time accuracy",
        "non-speech segments",
        "word error rate",
        "final p50 ms",
        "final p95 ms",
    ]


def test_check_caption_latency_of_client_replays() -> None:
    through_client = report(path="client", caption_ms={"p50": 3400, "p95": 6900})
    assert failures(through_client) == []
    slow = report(path="client", caption_ms={"p50": 3600, "p95": 7100})
    assert failures(slow) == ["caption p50 ms", "caption p95 ms"]
    gpu = report(engine={"profile": "gpu"}, wer=0.05, path="client", final_ms=None)
    assert "caption p50 ms" in failures(gpu | {"caption_ms": {"p50": 1600, "p95": 3000}})
    skipped = [c for c in check(report(), None) if c.name == "caption latency"]
    assert [c.ok for c in skipped] == [None]


def test_check_reports_regression_over_one_point() -> None:
    assert failures(report(wer=0.071), report(wer=0.06)) == ["word error rate against baseline"]
    assert failures(report(wer=0.07), report(wer=0.06)) == []


def test_check_translation_quality_latency_and_baseline() -> None:
    translated = report(chrf=55.0, translation_ms={"p50": 1200, "p95": 2500})
    assert failures(translated, report(chrf=55.5)) == []
    assert failures(report(chrf=49.9, translation_ms={"p50": 1600, "p95": 3100})) == [
        "chrF",
        "translation p50 ms",
        "translation p95 ms",
    ]
    assert failures(translated, report(chrf=56.1)) == ["chrF against baseline"]
    assert failures(translated, report(chrf=None)) == []


@pytest.mark.parametrize(
    ("keep", "translation", "lost"),
    [
        (("Priya Sharma", "48,500", "3.2"), "Priya Sharma trả 48.500 đô la cho bản 3,2.", []),
        (("Priya Sharma", "48,500"), "Bà Sharma trả 48 đô la.", ["Priya Sharma", "48,500"]),
        (("14", "2025"), "ngày 14 tháng 3 năm 2024", ["2025"]),
    ],
)
def test_missing_facts(keep: tuple[str, ...], translation: str, lost: list[str]) -> None:
    assert missing_facts(keep, translation) == lost


def test_repeats_detects_a_repeated_first_part() -> None:
    first = "Bảng điều khiển mới mà chúng tôi đã cho nhóm tài chính xem tuần trước"
    assert repeats(first, first + " giờ tải trong chưa đầy 2 giây.")
    assert not repeats(first, "giờ tải trong chưa đầy 2 giây.")


class ScriptedTranslator:
    def __init__(self, answers: dict[str, str]) -> None:
        self.answers = answers
        self.contexts: list[list[SegmentPair]] = []

    async def translate(
        self, text: str, context: Sequence[SegmentPair], on_text: OnText | None = None
    ) -> str:
        self.contexts.append(list(context))
        return self.answers[text]

    async def available(self) -> bool:
        return True


def test_run_case_reports_each_problem() -> None:
    case = Case("split", ("We met Anna on May 2", "to plan the launch."), keep=("Anna", "2"))
    good = ScriptedTranslator(
        {
            case.segments[0]: "Chúng tôi gặp Anna ngày 2 tháng 5",
            case.segments[1]: "để lên kế hoạch.",
        }
    )
    assert asyncio.run(run_case(good, case)).problems == []
    assert good.contexts[1] == [SegmentPair(case.segments[0], "Chúng tôi gặp Anna ngày 2 tháng 5")]
    bad = ScriptedTranslator(
        {
            case.segments[0]: "Chúng tôi gặp cô ấy",
            case.segments[1]: "Chúng tôi gặp cô ấy để lên kế hoạch.",
        }
    )
    assert asyncio.run(run_case(bad, case)).problems == [
        "lost Anna, 2",
        "repeats the previous part",
    ]
    short = Case("ok", ("Okay.",), max_words=3)
    long = ScriptedTranslator({"Okay.": "Vâng, tôi hiểu điều đó rồi."})
    assert asyncio.run(run_case(long, short)).problems == ["longer than 3 words"]
    idiom = Case("idiom", ("It was a piece of cake.",), avoid=("bánh",))
    literal = ScriptedTranslator({"It was a piece of cake.": "Đó là một miếng bánh."})
    assert asyncio.run(run_case(literal, idiom)).problems == ["word by word: bánh"]


def test_eval_cases_against_a_stub_server(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with LLMStub() as stub:
        path = tmp_path / "config.toml"
        path.write_text(
            "[profiles.llm]\nasr = { adapter = 'fake' }\n"
            f"mt = {{ adapter = 'openai', base_url = '{stub.url}', model = 'stub' }}\n"
        )
        out = tmp_path / "cases.json"
        code = main(["--config", str(path), "eval", "cases", "--profile", "llm", "--out", str(out)])
        stub.mode = "error"
        failing = main(["--config", str(path), "eval", "cases", "--profile", "llm"])
    printed = capsys.readouterr().out
    # the stub echoes the English, which keeps every fact and every filler
    assert code == 1 and printed.count("FAIL  ") > 1
    results = json.loads(out.read_text())["cases"]
    assert [r["name"] for r in results if r["problems"]] == ["idiom with fillers"]
    assert failing == 1 and "FAIL  thanks: translation failed: HTTPError" in printed


def test_check_skips_latency_for_fast_replays(tmp_path: Path) -> None:
    path = tmp_path / "report.json"
    path.write_text(json.dumps(report(pace="fast", final_ms=None)))
    assert main(["eval", "check", str(path), "--baseline", str(path)]) == 0
    path.write_text(json.dumps(report(wer=0.2)))
    assert main(["eval", "check", str(path), "--baseline", str(path)]) == 1


def test_layout_places_speech_and_nonspeech_at_known_positions() -> None:
    lead = np.zeros(SAMPLE_RATE // 2, dtype=np.float32)
    voice = np.full(SAMPLE_RATE, 0.01, dtype=np.float32)
    clips = [(np.concatenate([lead, voice, lead]), f"s{i}", f"v{i}") for i in range(6)]
    built = layout(clips)
    starts = [u.start_ms for u in built.utterances]
    assert starts[0] == 1500 and all(u.end_ms - u.start_ms == 1000 for u in built.utterances)
    step = 2000 + PAUSE_S * 1000
    assert starts[1] - starts[0] == step
    assert starts[2] - starts[1] == step + (NONSPEECH_S + PAUSE_S) * 1000
    assert [kind for *_, kind in built.nonspeech] == ["music", "silence"]
    for start, end, _ in built.nonspeech:
        assert all(u.end_ms <= start or u.start_ms >= end for u in built.utterances)
    audio = np.frombuffer(built.pcm, "<i2")
    music = built.nonspeech[0]
    assert np.abs(audio[music[0] * 16 : music[1] * 16]).max() > 5000


@pytest.mark.parametrize("realtime", [False, True])
def test_replay_against_the_fake_engine(tmp_path: Path, realtime: bool) -> None:
    tone = 0.5 * np.sin(np.arange(int(1.6 * SAMPLE_RATE)) * 0.1).astype(np.float32)
    built = layout([(tone, "m1 m2 m3 m4.", ".4m 3m 2m 1m")])
    with running_engine(tmp_path) as engine:
        result = asyncio.run(replay(engine.url, None, built.pcm[: 4 * SAMPLE_RATE * 2], realtime))
    metrics = score(built.utterances, result.received, result.sent)
    assert result.engine.profile == "fake"
    assert metrics["details"][0]["hypothesis"]
    assert (metrics["final_ms"] is not None) == realtime
    assert metrics["chrf"] is not None  # the fake profile translates


def test_replay_through_the_client_times_the_captions(tmp_path: Path) -> None:
    tone = 0.5 * np.sin(np.arange(int(1.6 * SAMPLE_RATE)) * 0.1).astype(np.float32)
    built = layout([(tone, "m1 m2 m3 m4.", ".4m 3m 2m 1m")])
    wav = tmp_path / "stream.wav"
    sf.write(wav, np.frombuffer(built.pcm[: 4 * SAMPLE_RATE * 2], "<i2"), SAMPLE_RATE)
    config = write_config(tmp_path)
    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        result = replay_through_client(load_config(config), config, wav)
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
    metrics = score(built.utterances, result.received, result.sent, result.shown)
    assert result.engine.profile == "fake"
    assert metrics["details"][0]["hypothesis"] == "m1 m2 m3 m4"  # closed by the pause
    assert metrics["caption_ms"] is not None and 0 < metrics["caption_ms"]["p50"] < 1500
    screen = score_screen(result.frames, result.received, result.sent or [])
    assert screen["phrases"] == 1 and screen["never_fully_visible"] == 0
    assert 0 < screen["first_words_ms"]["p50"] == screen["full_line_ms"]["p50"] < 1500
    assert not (tmp_path / "data" / "sessions").exists()  # not one of the user's sessions


def test_screen_score_counts_what_a_viewer_can_read() -> None:
    sent = [Sent(end_ms, end_ms / 1000) for end_ms in range(100, 20_001, 100)]
    received = [
        Received(final(1, 0, 2000, "One."), 3.0),
        Received(Translation(seg=1, text="Một hai ba"), 4.0),
        Received(final(2, 2000, 5000, "Two."), 6.0),
        Received(Translation(seg=2, text="Bốn"), 7.0),
        Received(final(3, 5000, 6000, "Three."), 7.0),
        Received(Translation(seg=3, error="timeout"), 9.0),
    ]
    frames = [
        Frame(4.0, [Row(1, 0, "Một ", 10)]),  # the second row does not fit yet
        Frame(5.0, [Row(1, 0, "Một ", 10), Row(1, 4, "hai ba", 40)]),
        Frame(7.0, [Row(1, 0, "Một ", 5), Row(1, 4, "hai ba", 35)]),  # one animated scroll
        Frame(7.1, [Row(1, 4, "hai ba", 10), Row(2, 0, "Bốn", 40)]),
        Frame(8.0, [Row(1, 4, "hai bé", 10), Row(2, 0, "Bốn", 40)]),  # a shown word changes
        Frame(9.0, [Row(2, 0, "Bốn", 40), Row(3, 0, "Three.", 70)]),
    ]
    assert score_screen(frames, received, sent) == {
        "first_words_ms": {"p50": 2050, "p95": 2095},
        "full_line_ms": {"p50": 2550, "p95": 2955},
        "phrases": 2,
        "never_fully_visible": 0,
        "rewrites": 1,
        "moves": 1,
        "reading_cps": {"p50": 2, "p95": 2},
    }
