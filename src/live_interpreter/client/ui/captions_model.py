"""The caption view model: which captions are visible, partial versus final text, status.

Plain Python: the Qt window only paints what `view()` returns. It is a session sink, so the
session controller feeds it the same events as the transcript store.
"""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from live_interpreter.protocol import (
    EngineInfo,
    Final,
    Message,
    Partial,
    Translation,
    TranslationDelta,
)

from ..audio.mic import MicState
from ..status import Status

MIC = "mic"
SETTINGS_FILE = "captions.json"  # in the data directory


@dataclass
class CaptionSettings:
    """The caption window's appearance, remembered between runs."""

    font_size: int = 24
    opacity: float = 0.75  # of the background; the text stays opaque
    show_original: bool = False
    geometry: list[int] | None = None  # x, y, width, height; None: the default place

    @classmethod
    def load(cls, path: Path, show_original: bool) -> CaptionSettings:
        """The saved settings; `show_original` from the configuration until the user changes
        it. A missing or broken file gives the defaults."""
        try:
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            known = {f.name for f in fields(cls)}
            return cls(**{k: v for k, v in data.items() if k in known})
        except (OSError, ValueError, TypeError):
            return cls(show_original=show_original)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self)) + "\n", encoding="utf-8")


@dataclass(frozen=True)
class CaptionLine:
    """One caption as the window shows it."""

    text: str
    """Vietnamese; the English original when not translated or partial; empty while the
    translation is pending."""
    original: str | None = None  # English under the translation, when the original is shown
    partial: bool = False  # English text still being spoken; may change
    stable: int = 0  # partial only: length of the prefix that no longer changes
    untranslated: bool = False
    seg: int = field(default=0, compare=False)


@dataclass
class _Caption:
    seg: int
    source: str
    original: str
    begun: str = ""  # the words of the translation so far, until all of it is there
    translation: str | None = None
    error: str | None = None

    @property
    def resolved(self) -> bool:
        return self.translation is not None or self.error is not None


class CaptionsModel:
    """Keeps the last captions of the shown sources; final text never changes once shown."""

    def __init__(
        self,
        lines: int = 3,
        show_original: bool = False,
        show_mic: bool = False,
        on_change: Callable[[], None] = lambda: None,
        on_shown: Callable[[int], None] = lambda seg: None,
    ) -> None:
        self.lines = lines
        self.show_original = show_original
        self.show_mic = show_mic
        self.on_change = on_change
        self.on_shown = on_shown  # a segment's Vietnamese caption (or its fallback) is visible
        self.status = Status("stopped")
        self.message: str | None = None  # the latest notice, such as a capture warning
        self.copilot = ""  # its state, while it runs
        self.microphone: MicState | None = None  # while it is captured
        self._captions: deque[_Caption] = deque()
        self._by_seg: dict[int, _Caption] = {}
        self._partials: dict[str, Partial] = {}

    def _shows(self, source: str) -> bool:
        return source != MIC or self.show_mic

    # Settings ------------------------------------------------------------------------------

    def set_show_original(self, on: bool) -> None:
        self.show_original = on
        self.on_change()

    def set_show_mic(self, on: bool) -> None:
        self.show_mic = on
        self.on_change()

    def clear(self) -> None:
        """Forget the captions of the previous session."""
        self._captions.clear()
        self._by_seg.clear()
        self._partials.clear()
        self.message = self.microphone = None
        self.on_change()

    # Session sink --------------------------------------------------------------------------

    def on_engine(self, from_ms: int, endpoint: str, info: EngineInfo) -> None:
        pass

    def on_status(self, text: str) -> None:
        self.message = text
        self.on_change()

    def set_copilot(self, text: str) -> None:
        self.copilot = text
        self.on_change()

    def set_microphone(self, state: MicState) -> None:
        self.microphone = state
        self.on_change()

    def on_state(self, status: Status) -> None:
        self.status = status
        if status.state in ("stopped", "error"):
            self._partials.clear()
            self.microphone = None
        self.on_change()

    def on_event(self, source: str, msg: Message) -> None:
        if isinstance(msg, Partial):
            self._partials[source] = msg
        elif isinstance(msg, Final):
            if (partial := self._partials.get(source)) and partial.seg == msg.seg:
                del self._partials[source]
            caption = _Caption(msg.seg, source, msg.text)
            self._captions.append(caption)
            self._by_seg[msg.seg] = caption
        elif isinstance(msg, TranslationDelta):
            caption = self._by_seg.get(msg.seg)
            if caption is None or caption.resolved:
                return
            caption.begun += msg.text
        elif isinstance(msg, Translation):
            caption = self._by_seg.get(msg.seg)
            if caption is None or caption.resolved:
                return
            caption.translation, caption.error = msg.text, msg.error
            self._trim()
            self.on_change()
            if self._shows(caption.source):
                self.on_shown(caption.seg)
            return
        else:
            return
        self.on_change()

    def _trim(self) -> None:
        """Drop the oldest captions that neither view can show any more."""
        while len(self._captions) > self.lines:
            resolved_after = sum(c.resolved for c in list(self._captions)[1:])
            if not self._captions[0].resolved or resolved_after < self.lines:
                return
            del self._by_seg[self._captions.popleft().seg]

    # View ----------------------------------------------------------------------------------

    def view(self) -> list[CaptionLine]:
        """The visible captions, oldest first, then the partial text of each shown source."""
        shown = [c for c in self._captions if self._shows(c.source)]
        if not self.show_original:
            shown = [c for c in shown if c.resolved or c.begun]
        lines = [self._line(c) for c in shown[-self.lines :]]
        if self.show_original:
            lines += [
                CaptionLine(p.text, partial=True, stable=p.stable, seg=p.seg)
                for source, p in self._partials.items()
                if self._shows(source)
            ]
        return lines

    def _line(self, caption: _Caption) -> CaptionLine:
        original = caption.original if self.show_original else None
        if caption.error is not None:
            return CaptionLine(caption.original, untranslated=True, seg=caption.seg)
        return CaptionLine(caption.translation or caption.begun, original, seg=caption.seg)
