"""The part of the app that thinks: `native/app` starts it and hears for it.

It reads lines of JSON from standard input and writes them to standard output:

- the app sends what he presses (`{"do": "start", "notes": "marta"}`), whether the words of a side
  are late (`{"slow": "them", "on": true}`), the words of both sides
  (`{"hear": "them", "seg", "text", "final", "start", "end", "db"}`), the words of a second
  recognition of the client (`{"ahead": "...", "final", "end"}`), when a voice starts and
  stops (`{"voice": "them", "on", "at"}`), and whether the sound of the Mac is digital silence
  (`{"silent": true}`);
- the brain sends events for the page (`{"show": [...]}`, see `page/page.js`), and
  `{"reconnect": true}` when the capture should be built again.

It ends when its input closes, and takes the commands it started with it.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from live_interpreter.config import Config, redact
from live_interpreter.protocol import Activity, Final, Partial

from ..copilot import consent, notes, recap
from ..copilot.coach import (
    LIMIT_REACHED,
    MIC,
    NOT_AVAILABLE,
    NOTHING_SAID,
    PREPARING,
    TYPED,
    Coach,
)
from ..copilot.gate import People
from ..copilot.models import AgreementNeeded, Gateway, ModelError, ModelRequest, open_gateway
from ..copilot.models.factory import create_model
from ..copilot.terms import Terms
from ..copilot.turns import Turns, common, words
from ..transcript import history
from ..transcript.journal import SessionWriter
from ..transcript.model import (
    EngineRecord,
    SegmentRecord,
    SessionInfo,
    TranscriptError,
    TranslationRecord,
    new_session_id,
)
from .ahead import Ahead
from .lost import Watch
from .translate import SYSTEM, Interpreter

THEM, ME = "them", "me"
SOURCES = {THEM: "system", ME: MIC}
THEM_IN_MIC = "mic-them"
# Limits against a mistake, not ones that a call reaches
TRANSLATIONS_PER_HOUR, REQUESTS_PER_HOUR = 9000, 3000
SUGGESTIONS = "copilot.jsonl"
NOTICES = {
    PREPARING: [{"k": "say", "kind": "wait"}],
    NOTHING_SAID: [{"k": "say", "kind": "none", "en": "Khách chưa nói gì."}],
    LIMIT_REACHED: [{"k": "alert", "text": "Đã hỏi quá nhiều. Bấm “Tôi nên nói gì?” khi cần."}],
}
OFFLINE = "Không nối được với Claude. Chữ tiếng Anh vẫn chạy."
LOST = "Không nghe được tiếng khách từ máy. Đang nghe tạm qua micro."
SILENT = "Máy im lặng khá lâu. Nếu khách đang nói, bấm Nối lại."
SLOW = "Máy đang bận nên chữ đến chậm. Lời khách vẫn được giữ, chữ sẽ hiện sau."
RECAP_WRITING = "Đang viết tóm tắt: hai bên đã hẹn gì, còn gì chưa rõ, và tin nhắn nháp."
RECAP_READY = "Tóm tắt đã xong, có sẵn tin nhắn nháp cho khách."
RECAP_COPIED = "Đã chép tin nhắn. Đọc lại trước khi gửi cho khách."
RECAP_FAILED = (
    "Chưa viết được tóm tắt. Nội dung cuộc gọi vẫn còn. "
    "Bấm Viết lại, hoặc chạy sau: uv run li recap {id}"
)

type Send = Callable[[dict[str, Any]], None]


class Call:
    """One call, from start to stop."""

    def __init__(self, config: Config, name: str, send: Send, again: int = 0) -> None:
        self.config = config
        self.send = send
        self.notes = notes.load(config.data_dir, name)
        self.terms = Terms.of(self.notes.public)
        self.turns = Turns()  # to know the voice of the client in the microphone
        self.watch = Watch()
        self.ahead = Ahead()
        self._open_seg, self._open_start = 0, None  # of the client: the segment that is not final
        self.suggested = ""
        self.suggestions = 0
        # After a restart in the middle of a call, the page still has the lines from before
        self._ids = itertools.count(100_000 * again + 1)
        self._lines: dict[tuple[str, int], int] = {}  # side and segment: number of the line
        self._mic_lines: list[tuple[int, Final]] = []  # that may turn out to be the client
        self._alert = ""
        self._warming: list[asyncio.Task[None]] = []
        started = datetime.now().astimezone()
        title = f"{name.capitalize() or 'Cuộc gọi'} {started:%Y-%m-%d %H:%M}"
        self.writer = SessionWriter(
            history.sessions_dir(config.data_dir),
            SessionInfo(
                new_session_id(started),
                title,
                started,
                sources=[{"source": source} for source in SOURCES.values()],
            ),
        )
        self.translator = open_gateway(config, config.live.translate, TRANSLATIONS_PER_HOUR)
        self.interpreter = Interpreter(self._ask, self._translated)
        self.coach = Coach(
            open_gateway(config, config.live.suggest, REQUESTS_PER_HOUR),
            self.notes,
            self,
            self._log,
            # Requests that he makes himself take the way of the translations, so that no
            # second large process waits for them
            Gateway(self.translator.model, REQUESTS_PER_HOUR),
            always=True,
        )
        self.writer.append(EngineRecord(0, recap.LIVE_APP, "live", "Apple", config.live.translate))

    def show(self, kind: str, say: str, vi: str, why: str) -> None:
        self.suggested = say
        self.suggestions += 1
        about = "" if kind == TYPED else self.coach.about
        self._page({"k": "say", "kind": kind, "en": say, "vi": vi, "why": why, "to": about})

    def beside(self, about: str, kind: str, say: str, vi: str, why: str) -> None:
        self.suggestions += 1
        self._page({"k": "beside", "kind": kind, "en": say, "vi": vi, "why": why, "to": about})

    def gist(self, vi: str, why: str) -> None:
        self._page({"k": "meaning", "vi": vi, "why": why})

    def hide(self) -> None:
        self._page({"k": "past"})

    def notice(self, text: str) -> None:
        if text.startswith(NOT_AVAILABLE):
            self._warn(OFFLINE)
        elif not text:
            self._warn("", only=OFFLINE)
        for event in NOTICES.get(text, []):
            self._page(event)

    def _page(self, *events: dict[str, Any]) -> None:
        self.send({"show": list(events)})

    def _warn(self, text: str, only: str = "", **button: str) -> None:
        """One warning at a time; `only` takes back that one and no other."""
        if text == self._alert or (only and only != self._alert):
            return
        self._alert = text
        self._page({"k": "alert", "text": text, **button})

    # Models ----------------------------------------------------------------------------------

    def warm_up(self) -> None:
        async def quietly(gateway: Gateway, system: str) -> None:
            with contextlib.suppress(ModelError):  # the first request tells
                await gateway.warm_up(system)

        coach = self.coach
        for gateway, system in (
            (self.translator, SYSTEM),
            (coach.gateway, coach.system),
        ):
            self._warming.append(asyncio.create_task(quietly(gateway, system)))

    async def _ask(self, prompt: str) -> str:
        try:
            answer = await self.translator.ask(ModelRequest(SYSTEM, prompt, 400, 4.0))
        except ModelError:
            self._warn(OFFLINE)
            raise
        self._warn("", only=OFFLINE)
        return answer

    # What is heard ---------------------------------------------------------------------------

    def voice(self, side: str, on: bool, at_ms: int) -> None:
        self.coach.on_event(SOURCES[side], Activity(speaking=on, at_ms=at_ms))

    def slow(self, on: bool) -> None:
        self._warn(SLOW if on else "", only="" if on else SLOW)

    def silent(self, on: bool) -> None:
        self.watch.silent(on, time.monotonic())
        if not on:
            self._warn("", only=LOST)
            self._warn("", only=SILENT)
            self._page({"k": "level", "them": 0, "me": 0, "lost": False})
            self._mic_lines.clear()

    def hear(
        self, side: str, seg: int, text: str, final: bool, start: int, end: int, db: int
    ) -> None:
        if side == THEM:
            self.ahead.first(text, final)
            self._open_seg, self._open_start = (seg + 1, None) if final else (seg, start)
            if not final:
                text = self.ahead.text() or text  # words on the screen must not go away again
        self._words(side, seg, text, final, start, end, db)

    def hear_ahead(self, text: str, final: bool, end: int) -> None:
        """The second recognition of the client. Its finals come with silence, and then the first
        one has the same words."""
        self.ahead.second(text, final)
        if not final and (text := self.ahead.text()):
            start = end if self._open_start is None else self._open_start
            self._words(THEM, self._open_seg, text, False, start, end, 0)

    def _words(
        self, side: str, seg: int, text: str, final: bool, start: int, end: int, db: int
    ) -> None:
        text = self.terms.correct(text)
        if (side, seg) not in self._lines:
            self._lines[side, seg] = next(self._ids)
        line = self._lines[side, seg]
        msg = (
            Final(seg=line, start_ms=start, end_ms=end, text=text, committed_ms=end)
            if final
            else Partial(seg=line, start_ms=start, end_ms=end, text=text, stable=0)
        )
        if side == THEM:
            self.watch.heard_them()
            self._client(msg)
            return
        echo = self.turns.is_echo(msg)
        if final:
            self.watch.level(db, echo)
        if echo:
            self.coach.on_event(MIC, msg)
            return
        if self.watch.lost and not self.watch.may_be_him(db) and not self._reads_aloud(text):
            self._client(msg, mic=True)
            return
        self.coach.on_event(MIC, msg)
        if final and words(text):
            self._page({"k": "line", "id": line, "who": ME, "en": text, "at": start})
            self.writer.append(SegmentRecord(line, MIC, start, end, text))
        if not self._reads_aloud(text):
            self._missing(msg, db)

    def _client(self, msg: Partial | Final, mic: bool = False) -> None:
        final = isinstance(msg, Final)
        self.turns.heard(msg)
        if final:
            self.turns.next_turn()
        at = msg.start_ms
        self._page({"k": "line", "id": msg.seg, "who": THEM, "en": msg.text, "mic": mic, "at": at})
        self.interpreter.heard(msg.seg, msg.text, final)
        self.coach.on_event(SOURCES[THEM], msg)
        if final:
            source = THEM_IN_MIC if mic else SOURCES[THEM]
            self.writer.append(SegmentRecord(msg.seg, source, msg.start_ms, msg.end_ms, msg.text))

    def _reads_aloud(self, text: str) -> bool:
        said = words(text)
        return len(said) >= 3 and common(said, words(self.suggested)) >= 0.6 * len(said)

    def _missing(self, msg: Partial | Final, db: int) -> None:
        """Somebody speaks and the Mac is silent: is it the client, heard only here?"""
        if isinstance(msg, Final):
            self._mic_lines = [*self._mic_lines[-2:], (msg.seg, msg)]
        step = self.watch.spoken(msg.seg, len(words(msg.text)), db, time.monotonic())
        if step == "reconnect":
            self.send({"reconnect": True})
        elif step == "silent":
            self._warn(SILENT, button="Nối lại", action="reconnect")
        elif step == "lost":
            self._warn(LOST, button="Nối lại", action="reconnect")
            self._page({"k": "level", "them": 0, "me": 0, "lost": True})
            for line, said in self._mic_lines:  # they were shown as his own
                self._page({"k": "drop", "id": line})
                self._client(said, mic=True)
            self._mic_lines.clear()
            if isinstance(msg, Partial):
                self._client(msg, mic=True)

    def _translated(self, line: int, vi: str, done: bool) -> None:
        failed = done and not vi
        self._page({"k": "line", "id": line, "who": THEM, "vi": vi, "failed": failed, "done": done})
        if done:
            self.writer.append(TranslationRecord(line, vi or None, None if vi else "no answer"))

    def _log(self, entry: dict[str, Any]) -> None:
        with contextlib.suppress(OSError), (self.writer.directory / SUGGESTIONS).open("a") as file:
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")

    async def end(self) -> tuple[Path | None, float]:
        """The directory with the text, and how long the call was."""
        for task in self._warming:
            task.cancel()
        await asyncio.gather(*self._warming, return_exceptions=True)
        await self.interpreter.aclose()
        await self.coach.aclose()
        await self.translator.aclose()
        ended = datetime.now().astimezone()
        directory = self.writer.finish(ended)
        if directory:
            history.write_exports(directory)
            report = {"translation": self.translator.report(), "copilot": self.coach.report()}
            (directory / "metrics.json").write_text(json.dumps(report, indent=2) + "\n")
        return directory, (ended - self.writer.info.started_at).total_seconds()


class Brain:
    def __init__(self, config: Config, send: Send) -> None:
        self.config = config
        self.send = send
        self.call: Call | None = None
        self.saved: Path | None = None
        self.notes: notes.Notes | None = None  # of the saved call
        self._recaps: set[asyncio.Task[None]] = set()

    def _page(self, *events: dict[str, Any]) -> None:
        self.send({"show": list(events)})

    def _recipients(self) -> list[str]:
        """Who receives text; the user agrees to each once."""
        live = self.config.live
        found = [create_model(self.config, n).recipient for n in (live.suggest, live.translate)]
        return sorted({name for name in found if name})

    def agreed(self) -> bool:
        return all(consent.agreed(self.config.data_dir, name) for name in self._recipients())

    def _agree(self) -> None:
        for recipient in self._recipients():
            if not consent.agreed(self.config.data_dir, recipient):
                consent.agree(self.config.data_dir, recipient)

    def list_notes(self, chosen: str = "") -> None:
        data = self.config.data_dir
        listed = []
        for name in notes.names(data):
            try:
                others = People.of(notes.load(data, name).public).others
            except notes.NotesError as exc:
                others = [str(exc)]
            about = ", ".join(sorted(other.capitalize() for other in others))
            listed.append({"name": name, "title": name.capitalize(), "about": about})
        recipient = ", ".join(self._recipients()) or "không ai"
        self._page(
            {"k": "notes", "list": listed, "chosen": chosen or self.config.copilot.notes}
            | {"agreed": self.agreed(), "recipient": recipient}
        )

    def _start(self, name: str, again: int) -> None:
        try:
            self.call = Call(self.config, name, self.send, again)
        except notes.NotesError:
            text = f"Không đọc được ghi chú “{name}”. Đang chạy không có ghi chú."
            self._page({"k": "alert", "text": text})
            self.call = Call(self.config, "", self.send, again)
        self.call.warm_up()

    async def _stop(self) -> None:
        call, self.call = self.call, None
        if call is None:
            return
        self.saved, seconds = await call.end()
        self.notes = call.notes
        length = f"{round(seconds / 60)} phút" if seconds >= 60 else f"{round(seconds)} giây"
        kept = "Nội dung đã lưu trên máy này." if self.saved else "Không có lời nào để lưu."
        summary = f"{length}, {call.suggestions} câu gợi ý. {kept}"
        self._page({"k": "ended", "summary": summary, "saved": self.saved is not None})
        self.list_notes()

    # The recap ---------------------------------------------------------------------------------

    def _write_recap(self) -> None:
        """Beside everything else, so that the next call can start meanwhile."""
        if self.saved and self.notes:
            self._tell_recap(self.saved, "writing", RECAP_WRITING)
            task = asyncio.create_task(self._recap(self.saved, self.notes))
            self._recaps.add(task)
            task.add_done_callback(self._recaps.discard)

    async def _recap(self, directory: Path, chosen: notes.Notes) -> None:
        try:
            await recap.create(self.config, directory, chosen)
        except (ModelError, TranscriptError, OSError) as exc:
            print(f"brain: no recap: {redact(str(exc))}", file=sys.stderr)
            self._tell_recap(directory, "failed", RECAP_FAILED.format(id=directory.name))
        else:
            self._tell_recap(directory, "ready", RECAP_READY)

    def _tell_recap(self, directory: Path, state: str, text: str) -> None:
        if directory == self.saved:  # the page shows the last call only
            self._page({"k": "recap", "state": state, "text": text})

    def _copy_message(self, directory: Path) -> None:
        text = recap.message(directory)
        utf8 = {
            **os.environ,
            "LC_ALL": "en_US.UTF-8",
        }  # an app has no locale, and names have accents
        subprocess.run(["pbcopy"], input=text.encode(), env=utf8, check=True)
        self._tell_recap(directory, "ready", RECAP_COPIED)

    def _open(self, name: str) -> None:
        path = self.config.data_dir / notes.CONTEXTS
        path = path / name if name in notes.names(self.config.data_dir) else path
        path.mkdir(parents=True, exist_ok=True)
        file = path / "notes.md"
        subprocess.run(["open", str(file if file.is_file() else path)], check=False)

    async def handle(self, message: dict[str, Any]) -> None:
        call = self.call
        if side := message.get("hear"):
            if call:
                keys = ("seg", "text", "final", "start", "end", "db")
                call.hear(side, *(message[key] for key in keys))
        elif "ahead" in message:
            if call:
                call.hear_ahead(message["ahead"], message["final"], message["end"])
        elif side := message.get("voice"):
            if call:
                call.voice(side, message["on"], message["at"])
        elif "silent" in message:
            if call:
                call.silent(message["silent"])
        elif side := message.get("slow"):
            if call and side == THEM:
                call.slow(message["on"])
        else:
            await self._pressed(message["do"], message)

    async def _pressed(self, action: str, message: dict[str, Any]) -> None:
        call = self.call
        if action == "agree":  # the button to start says so
            self._agree()
        elif action == "start":
            await self._stop()
            self._start(message.get("notes", ""), message.get("again", 0))
        elif action == "stop":
            await self._stop()
            self._write_recap()
        elif action == "write-recap":
            self._write_recap()
        elif action == "open-recap" and self.saved:
            history.open_file(self.saved / recap.RECAP_MD)
        elif action == "copy-message" and self.saved:
            self._copy_message(self.saved)
        elif action == "open-notes":
            self._open(message.get("name", ""))
        elif action == "new-notes":
            name = message["name"].strip()
            with contextlib.suppress(notes.NotesError):
                notes.new(self.config.data_dir, name)
            self.list_notes(name)
            self._open(name)
        elif action == "transcript" and self.saved:
            history.open_markdown(self.saved)
        elif action == "help" and call:
            call.coach.help()
        elif action == "type" and call:
            call.coach.say_in_english(message["text"])
        elif action == "reconnect" and call:
            call.watch.reconnected(time.monotonic())

    async def close(self) -> None:
        for task in self._recaps:
            task.cancel()  # the app must end soon; `li recap` can still write it
        await asyncio.gather(*self._recaps, return_exceptions=True)
        await self._stop()


async def serve(config: Config) -> None:
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=1 << 20)
    await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer)

    def send(message: dict[str, Any]) -> None:
        with contextlib.suppress(BrokenPipeError):  # the app has crashed; the input ends next
            sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
            sys.stdout.flush()

    brain = Brain(config, send)
    history.recover_all(history.sessions_dir(config.data_dir))
    brain.list_notes()
    send({"ready": True, "agreed": brain.agreed()})
    try:
        while line := await reader.readline():
            try:
                await brain.handle(json.loads(line))
            except AgreementNeeded:
                raise
            except Exception as exc:  # one bad moment must not end the call
                print(f"brain: {type(exc).__name__}: {redact(str(exc))}", file=sys.stderr)
    finally:
        await brain.close()


def run(config: Config) -> int:
    asyncio.run(serve(config))
    return 0
