"""Stream protocol v1: the JSON messages between a client and an engine.

One WebSocket connection carries one stream.
Text frames carry the JSON messages defined here; binary frames carry raw audio.
This module is pure data: no I/O and no imports from the rest of the project.
"""

from __future__ import annotations

import dataclasses
import json
import types
from dataclasses import MISSING, dataclass, field
from typing import Any, ClassVar, Union, get_args, get_origin, get_type_hints

PROTOCOL_VERSION = 1
STREAM_PATH = "/stream"
HEALTH_PATH = "/health"
AUDIO_ENCODING = "pcm_s16le"
SAMPLE_RATE = 16000
CHANNELS = 1
BYTES_PER_SAMPLE = 2


class ProtocolError(ValueError):
    """A message that cannot be decoded or that breaks a rule of the protocol."""


def doc(text: str, default: Any = MISSING) -> Any:
    """A dataclass field with its documentation; a default makes it optional on the wire."""
    return field(default=default, metadata={"doc": text})


@dataclass(frozen=True, kw_only=True)
class AudioFormat:
    """Format of the binary audio frames."""

    encoding: str = doc(f"Sample encoding; only `{AUDIO_ENCODING}` exists in v1.")
    sample_rate: int = doc(f"Samples per second; only {SAMPLE_RATE} exists in v1.")
    channels: int = doc(f"Number of channels; only {CHANNELS} exists in v1.")


@dataclass(frozen=True, kw_only=True)
class EngineInfo:
    """Identity of an engine."""

    version: str = doc("Engine program version.")
    profile: str = doc("Name of the engine profile.")
    asr: str = doc("Speech recognition adapter and model.")
    mt: str | None = doc("Translation adapter and model; absent when the profile has none.", None)
    mt_available: bool = doc("Whether translation can be used right now.")


@dataclass(frozen=True, kw_only=True)
class Health:
    """Answer of the health check, a plain HTTP GET on the stream port."""

    state: str = doc("`loading` while models load, then `ready`.")
    engine: EngineInfo = doc("Engine identity.")
    streams: int = doc("Number of open streams.")

    def validate(self) -> None:
        if self.state not in ("loading", "ready"):
            raise ProtocolError(f"health.state: expected 'loading' or 'ready', got {self.state!r}")


@dataclass(frozen=True, kw_only=True)
class Message:
    """Base of all stream messages; `TYPE` is the value of the `type` field on the wire."""

    TYPE: ClassVar[str]
    SENDER: ClassVar[str]

    def validate(self) -> None:
        """Rules that involve more than one field."""


def _check_range(msg: Any) -> None:
    if msg.end_ms < msg.start_ms:
        raise ProtocolError(f"{msg.TYPE}: end_ms {msg.end_ms} is before start_ms {msg.start_ms}")


@dataclass(frozen=True, kw_only=True)
class Start(Message):
    """Opens the stream. Must be the first message; audio may follow only after `ready`."""

    TYPE = "start"
    SENDER = "client"
    protocol: int = doc(f"Protocol version; {PROTOCOL_VERSION} for this document.")
    audio: AudioFormat = doc("Format of the binary audio frames.")
    source_lang: str = doc("Language of the speech, `en`.")
    target_lang: str = doc("Language of the translation, `vi`.")
    offset_ms: int = doc("Session timeline position of the first audio sample.", 0)
    translate: bool = doc("Whether to translate final segments.", True)


@dataclass(frozen=True, kw_only=True)
class Stop(Message):
    """Asks for an orderly stop: the engine finalises, translates, then sends `closed`."""

    TYPE = "stop"
    SENDER = "client"


@dataclass(frozen=True, kw_only=True)
class Ready(Message):
    """The stream is accepted; the client may send audio."""

    TYPE = "ready"
    SENDER = "engine"
    stream: str = doc("Stream identifier, for logs.")
    engine: EngineInfo = doc("Engine identity.")


@dataclass(frozen=True, kw_only=True)
class Partial(Message):
    """Current text of the open segment; replaces the previous partial of the same segment."""

    TYPE = "partial"
    SENDER = "engine"
    seg: int = doc("Segment number in this stream, from 1.")
    start_ms: int = doc("Segment start on the session timeline.")
    end_ms: int = doc("End of the text so far on the session timeline.")
    text: str = doc("Full current text of the segment.")
    stable: int = doc("Length of the prefix of `text` that will not change.")

    def validate(self) -> None:
        _check_range(self)
        if self.stable > len(self.text):
            raise ProtocolError(f"partial: stable {self.stable} exceeds text length")


@dataclass(frozen=True, kw_only=True)
class Final(Message):
    """The closed segment; its text and times never change. Exactly one per segment."""

    TYPE = "final"
    SENDER = "engine"
    seg: int = doc("Segment number in this stream; finals are consecutive.")
    start_ms: int = doc("Segment start on the session timeline.")
    end_ms: int = doc("Segment end on the session timeline.")
    text: str = doc("Final text of the segment.")
    committed_ms: int = doc("Committed position; at least `end_ms`, never decreases.")

    def validate(self) -> None:
        _check_range(self)


@dataclass(frozen=True, kw_only=True)
class Activity(Message):
    """Speech in the stream starts, pauses or goes on.

    An engine may leave these events out, for example while it is overloaded.
    The words before a pause have been sent before it, and a pause does not close the segment."""

    TYPE = "activity"
    SENDER = "engine"
    speaking: bool = doc("Whether somebody speaks from this position on.")
    at_ms: int = doc("Position on the session timeline where speech started or stopped.")


@dataclass(frozen=True, kw_only=True)
class TranslationDelta(Message):
    """The next words of a translation that is still being produced. Optional: any number of
    these may come between a final and its `translation`, which holds the whole text and
    replaces them."""

    TYPE = "translation_delta"
    SENDER = "engine"
    seg: int = doc("Segment number of the final this translates.")
    text: str = doc("Text to append to the earlier deltas of the segment.")


@dataclass(frozen=True, kw_only=True)
class Translation(Message):
    """Translation of one final segment, after its final and in segment order."""

    TYPE = "translation"
    SENDER = "engine"
    seg: int = doc("Segment number of the final this translates.")
    text: str | None = doc("Translated text; absent when `error` is given.", None)
    error: str | None = doc("Why there is no translation; absent when `text` is given.", None)

    def validate(self) -> None:
        if (self.text is None) == (self.error is None):
            raise ProtocolError("translation: exactly one of text and error must be given")


@dataclass(frozen=True, kw_only=True)
class Stats(Message):
    """Sent at least every 5 seconds while the stream is open. Never carries text."""

    TYPE = "stats"
    SENDER = "engine"
    received_ms: int = doc("Session timeline position of the end of the audio received.")
    committed_ms: int = doc("Committed position; never decreases.")
    lag_ms: int = doc("Audio received but not yet processed.")
    asr_ms: int | None = doc("Mean recognition call time since the last stats event.", None)
    mt_ms: int | None = doc("Mean translation time since the last stats event.", None)


@dataclass(frozen=True, kw_only=True)
class Gap(Message):
    """Audio in this range was received but discarded, and will never be processed."""

    TYPE = "gap"
    SENDER = "engine"
    start_ms: int = doc("Start of the discarded range on the session timeline.")
    end_ms: int = doc("End of the discarded range on the session timeline.")
    reason: str = doc("Why the audio was discarded, for example `overload`.")

    def validate(self) -> None:
        _check_range(self)


@dataclass(frozen=True, kw_only=True)
class Error(Message):
    """A problem. After a fatal error the engine sends `closed` and ends the stream."""

    TYPE = "error"
    SENDER = "engine"
    code: str = doc("Stable code, for example `unsupported_protocol`.")
    message: str = doc("Human-readable explanation.")
    fatal: bool = doc("Whether the stream ends because of this error.")


@dataclass(frozen=True, kw_only=True)
class Closed(Message):
    """Last message of a stream; the engine keeps nothing of it afterwards."""

    TYPE = "closed"
    SENDER = "engine"
    reason: str = doc("Why the stream ended, for example `stopped` or `error`.")


MESSAGES: dict[str, type[Message]] = {
    cls.TYPE: cls
    for cls in (
        Start,
        Stop,
        Ready,
        Partial,
        Final,
        Activity,
        TranslationDelta,
        Translation,
        Stats,
        Gap,
        Error,
        Closed,
    )
}
Event = (
    Ready
    | Partial
    | Final
    | Activity
    | TranslationDelta
    | Translation
    | Stats
    | Gap
    | Error
    | Closed
)

_TYPE_NAMES = {int: "integer", str: "string", bool: "boolean"}


def _to_dict(obj: Any) -> dict[str, Any]:
    return {
        f.name: _to_dict(value) if dataclasses.is_dataclass(value) else value
        for f in dataclasses.fields(obj)
        if (value := getattr(obj, f.name)) is not None
    }


def encode(msg: Message) -> str:
    """JSON text of a message. Fields whose value is None are left out."""
    return json.dumps({"type": msg.TYPE, **_to_dict(msg)}, ensure_ascii=False)


def _value(where: str, value: Any, hint: Any) -> Any:
    if get_origin(hint) in (Union, types.UnionType):
        if value is None:
            return None
        (hint,) = [arg for arg in get_args(hint) if arg is not type(None)]
    if dataclasses.is_dataclass(hint):
        if not isinstance(value, dict):
            raise ProtocolError(f"{where}: expected object, got {_json_type(value)}")
        return _build(where, hint, value)  # type: ignore[arg-type]
    # bool is an int in Python, but not on the wire.
    if type(value) is not hint:
        raise ProtocolError(f"{where}: expected {_TYPE_NAMES[hint]}, got {_json_type(value)}")
    if hint is int and value < 0:
        raise ProtocolError(f"{where}: must not be negative, got {value}")
    return value


def _json_type(value: Any) -> str:
    names = {dict: "object", list: "array", type(None): "null", float: "number"}
    return names.get(type(value)) or _TYPE_NAMES.get(type(value), type(value).__name__)


def _build[T](where: str, cls: type[T], data: dict[str, Any]) -> T:
    hints = get_type_hints(cls)
    kwargs: dict[str, Any] = {}
    for f in dataclasses.fields(cls):  # type: ignore[arg-type]
        if f.name in data:
            kwargs[f.name] = _value(f"{where}.{f.name}", data[f.name], hints[f.name])
        elif f.default is MISSING:
            raise ProtocolError(f"{where}: missing field '{f.name}'")
    obj = cls(**kwargs)
    if validate := getattr(obj, "validate", None):
        validate()
    return obj


def _parse(text: str | bytes) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ProtocolError(f"not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ProtocolError(f"expected a JSON object, got {_json_type(data)}")
    return data


def decode(text: str | bytes) -> Message | None:
    """Decode a message; None for an unknown message type, which readers skip.

    Unknown fields are ignored. Raises ProtocolError for malformed input.
    """
    data = _parse(text)
    kind = data.get("type")
    if not isinstance(kind, str):
        raise ProtocolError("message has no string field 'type'")
    cls = MESSAGES.get(kind)
    return _build(kind, cls, data) if cls else None


def decode_health(text: str | bytes) -> Health:
    return _build("health", Health, _parse(text))


def encode_health(health: Health) -> str:
    return json.dumps(_to_dict(health), ensure_ascii=False)


def field_rows(cls: type) -> list[tuple[str, str, str, str]]:
    """(name, type, required, meaning) of each wire field, for the generated documentation."""
    hints = get_type_hints(cls)
    rows = []
    for f in dataclasses.fields(cls):
        hint: Any = hints[f.name]
        if get_origin(hint) in (Union, types.UnionType):
            (hint,) = [arg for arg in get_args(hint) if arg is not type(None)]
        type_name = _TYPE_NAMES.get(hint) or f"object ({hint.__name__})"
        if f.default is MISSING:
            required = "yes"
        elif f.default is None:
            required = "no"
        else:
            required = f"no, default `{json.dumps(f.default)}`"
        rows.append((f.name, type_name, required, f.metadata["doc"]))
    return rows
