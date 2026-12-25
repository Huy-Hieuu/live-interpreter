import json
from pathlib import Path

import pytest

from live_interpreter.protocol import (
    MESSAGES,
    PROTOCOL_VERSION,
    Activity,
    AudioFormat,
    Closed,
    EngineInfo,
    Error,
    Final,
    Gap,
    Health,
    Message,
    Partial,
    ProtocolError,
    Ready,
    Start,
    Stats,
    Stop,
    Translation,
    TranslationDelta,
    decode,
    decode_health,
    encode,
    encode_health,
)
from live_interpreter.protocol.docs import render_markdown

DOCS = Path(__file__).resolve().parents[2] / "docs" / "protocol.md"
ENGINE = EngineInfo(version="0.1.0", profile="fake", asr="fake", mt="fake", mt_available=True)
AUDIO = AudioFormat(encoding="pcm_s16le", sample_rate=16000, channels=1)

SAMPLES: list[Message] = [
    Start(protocol=1, audio=AUDIO, source_lang="en", target_lang="vi", offset_ms=600000),
    Stop(),
    Ready(stream="s1", engine=ENGINE),
    Partial(seg=1, start_ms=0, end_ms=800, text="Hello wor", stable=6),
    Final(seg=1, start_ms=0, end_ms=1200, text="Hello world.", committed_ms=1500),
    Activity(speaking=False, at_ms=1200),
    TranslationDelta(seg=1, text="Xin chào"),
    Translation(seg=1, text="Xin chào thế giới."),
    Translation(seg=2, error="timeout"),
    Stats(received_ms=5000, committed_ms=1500, lag_ms=120, asr_ms=80),
    Gap(start_ms=10000, end_ms=25000, reason="overload"),
    Error(code="unsupported_protocol", message="Protocol 2 is not supported.", fatal=True),
    Closed(reason="stopped"),
]


def test_every_message_type_has_a_sample() -> None:
    assert {type(m) for m in SAMPLES} == set(MESSAGES.values())


@pytest.mark.parametrize("msg", SAMPLES, ids=lambda m: m.TYPE)
def test_round_trip(msg: Message) -> None:
    text = encode(msg)
    assert json.loads(text)["type"] == msg.TYPE
    assert decode(text) == msg


def test_none_fields_are_left_out_and_defaults_apply() -> None:
    assert json.loads(encode(Translation(seg=3, text="x"))) == {
        "type": "translation",
        "seg": 3,
        "text": "x",
    }
    start = decode(
        '{"type": "start", "protocol": 1, "source_lang": "en", "target_lang": "vi",'
        ' "audio": {"encoding": "pcm_s16le", "sample_rate": 16000, "channels": 1}}'
    )
    assert isinstance(start, Start)
    assert (start.offset_ms, start.translate) == (0, True)


def test_unknown_fields_are_ignored() -> None:
    data = json.loads(encode(SAMPLES[3]))
    data["speaker"] = "A"
    assert decode(json.dumps(data)) == SAMPLES[3]


def test_unknown_message_type_is_skipped() -> None:
    assert decode('{"type": "unknown_event", "seg": 1, "text": "x"}') is None


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("{not json", "not valid JSON"),
        ("[1, 2]", "expected a JSON object, got array"),
        ('{"seg": 1}', "no string field 'type'"),
        ('{"type": "closed"}', "closed: missing field 'reason'"),
        ('{"type": "gap", "start_ms": "1", "end_ms": 2, "reason": "x"}', "gap.start_ms: expected"),
        ('{"type": "gap", "start_ms": true, "end_ms": 2, "reason": "x"}', "got boolean"),
        ('{"type": "gap", "start_ms": 1.5, "end_ms": 2, "reason": "x"}', "got number"),
        ('{"type": "gap", "start_ms": -1, "end_ms": 2, "reason": "x"}', "must not be negative"),
        ('{"type": "gap", "start_ms": 5, "end_ms": 2, "reason": "x"}', "is before start_ms"),
        (
            '{"type": "error", "code": "x", "message": "y", "fatal": 1}',
            "error.fatal: expected bool",
        ),
        ('{"type": "translation", "seg": 1}', "exactly one of text and error"),
        ('{"type": "translation", "seg": 1, "text": "a", "error": "b"}', "exactly one of"),
        ('{"type": "translation", "seg": 1, "text": null}', "exactly one of"),
        (
            '{"type": "partial", "seg": 1, "start_ms": 0, "end_ms": 1, "text": "ab", "stable": 3}',
            "stable 3 exceeds text length",
        ),
        (
            '{"type": "ready", "stream": "s", "engine": "fake"}',
            "ready.engine: expected object, got string",
        ),
        (
            '{"type": "start", "protocol": 1, "source_lang": "en", "target_lang": "vi",'
            ' "audio": {"encoding": "pcm_s16le", "channels": 1}}',
            "start.audio: missing field 'sample_rate'",
        ),
    ],
)
def test_malformed_input_is_rejected_with_a_clear_error(text: str, error: str) -> None:
    with pytest.raises(ProtocolError, match=error):
        decode(text)


def test_health_round_trip_and_state_check() -> None:
    health = Health(state="loading", engine=ENGINE, streams=0)
    assert decode_health(encode_health(health)) == health
    with pytest.raises(ProtocolError, match="health.state"):
        decode_health(encode_health(Health(state="busy", engine=ENGINE, streams=0)))


def test_protocol_version_is_one() -> None:
    assert PROTOCOL_VERSION == 1


def test_docs_are_up_to_date() -> None:
    assert DOCS.read_text(encoding="utf-8") == render_markdown(), (
        "docs/protocol.md is out of date: run `uv run python scripts/generate_protocol_docs.py`"
    )
