"""`transcript.md`: the transcript as a document a person can read without any tool."""

from __future__ import annotations

from .model import SOURCE_LABELS, GapRecord, Segment, Transcript, clock


def _duration(transcript: Transcript) -> str:
    session = transcript.session
    if session.ended_at is None:
        return "in progress"
    seconds = int((session.ended_at - session.started_at).total_seconds())
    return f"{seconds // 60} min" if seconds >= 60 else f"{seconds} s"


def _source_name(entry: dict[str, str]) -> str:
    return f"{entry['source']} ({entry['name']})" if entry.get("name") else entry["source"]


def _seconds(ms: int) -> str:
    return f"{ms / 1000:g} s"


def export_markdown(transcript: Transcript) -> str:
    session = transcript.session
    started = session.started_at
    offset = started.strftime("%z")
    lines = [
        f"# {session.title}",
        "",
        f"- Date: {started:%Y-%m-%d %H:%M} ({offset[:3]}:{offset[3:]})",
        f"- Duration: {_duration(transcript)}",
        f"- Languages: {session.source_lang} -> {session.target_lang}",
        f"- Sources: {', '.join(_source_name(s) for s in session.sources)}",
    ]
    if transcript.engines:
        engines = ", ".join(
            f"{e.endpoint} (profile {e.profile}, asr {e.asr}, mt {e.mt or 'none'})"
            f" from {clock(e.from_ms)}"
            for e in transcript.engines
        )
        lines.append(f"- Engines: {engines}")
    if session.recovered:
        lines.append("- Recovered after the application stopped unexpectedly.")
    lines += ["", "## Transcript"]

    # Segments and gaps in one sequence by start time; a gap goes before a segment at the
    # same position.
    items: list[Segment | GapRecord] = [*transcript.gaps, *transcript.segments]
    items.sort(key=lambda item: (item.start_ms, isinstance(item, Segment)))
    for item in items:
        lines.append("")
        if isinstance(item, GapRecord):
            reason = item.reason.replace("_", " ")
            length = _seconds(item.end_ms - item.start_ms)
            lines.append(f"_[{clock(item.start_ms)}] Gap of {length} on {item.source}: {reason}._")
            continue
        label = SOURCE_LABELS.get(item.source, item.source)
        lines.append(f"**[{clock(item.start_ms)}] {label}**")
        lines.append(item.text)
        lines.append(f"> {item.translation}" if item.translation else "> (not translated)")
    return "\n".join(lines) + "\n"
