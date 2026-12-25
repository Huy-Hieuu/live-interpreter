"""One stream: negotiation, then the pipeline for its audio. Owns all of the stream's state.

Positions are counted in samples of the stream's audio and turned into session timeline
milliseconds with the start offset, so the wall clock never affects timestamps.
"""

from __future__ import annotations

import asyncio
import statistics
import time
from collections import deque
from collections.abc import Callable, Sequence
from functools import partial
from typing import NoReturn

import numpy as np
from websockets.asyncio.server import ServerConnection
from websockets.exceptions import ConnectionClosed

from live_interpreter.protocol import (
    AUDIO_ENCODING,
    CHANNELS,
    PROTOCOL_VERSION,
    SAMPLE_RATE,
    Activity,
    Closed,
    Error,
    Final,
    Gap,
    Message,
    Partial,
    ProtocolError,
    Ready,
    Start,
    Stats,
    Stop,
    Translation,
    decode,
    encode,
)

from .log import log, log_text
from .models import ModelHost
from .pipeline.segmenter import Segmenter, join
from .pipeline.translation import TranslationQueue
from .pipeline.vad import Heard, Speech, Voice
from .ports import FloatAudio, Hypothesis, Word

LANGUAGE_PAIRS = {("en", "vi")}
SAMPLES_PER_MS = SAMPLE_RATE // 1000
STATS_INTERVAL_S = 5.0
PARTIAL_LAG_MS = 500
LAGGED_PARTIAL_INTERVAL_S = 1.0
LOAD_WINDOW_SAMPLES = 5 * SAMPLE_RATE
STOP_BUDGET_S = 8.0  # the spec allows 10 s from stop to closed
MAX_INPUT_SAMPLES = 120 * SAMPLE_RATE  # beyond this the oldest input is dropped, with a gap
SUMMARY_SAMPLES = 4096  # recent call times kept for the summary percentiles


class StreamClosed(Exception):
    """The stream has ended; nothing more is sent."""


def _mean_ms(times: list[float]) -> int | None:
    mean = round(sum(times) / len(times) * 1000) if times else None
    times.clear()
    return mean


def _percentiles_ms(times: deque[float]) -> dict[str, int]:
    if len(times) < 2:
        return {}
    cuts = statistics.quantiles(times, n=10)
    return {"p50_ms": round(cuts[4] * 1000), "p90_ms": round(cuts[8] * 1000)}


class Stream:
    def __init__(self, conn: ServerConnection, host: ModelHost, stream_id: str) -> None:
        self.conn = conn
        self.host = host
        self.id = stream_id
        self._send_lock = asyncio.Lock()
        # Input buffer: (position in samples, PCM) waiting to be processed.
        self.input: deque[tuple[int, bytes]] = deque()
        self.queued = 0  # samples in the input buffer
        self.input_ready = asyncio.Event()
        self.input_done = False  # stop received or connection lost
        self.stop_deadline: float | None = None
        self.odd_byte = b""
        self.received = 0  # samples received
        self.processed = 0  # input samples consumed
        self.utterance_start = 0  # sample where the transcriber's current utterance began
        self.vad = host.vad_model.new_stream() if host.vad_model else None
        self._speaking = False
        self.offset_ms = 0
        self.committed_ms = 0
        self.seg = 0  # number of the last final segment
        self.last_partial: tuple[int, str] | None = None
        self.last_partial_at = 0.0
        self.segmenter = Segmenter()
        self.asr_times: list[float] = []  # since the last stats event
        self.mt_times: list[float] = []
        self.asr_recent: deque[float] = deque(maxlen=SUMMARY_SAMPLES)  # for the summary
        self.asr_total = 0.0
        self.recent_load: deque[tuple[float, int]] = deque()
        self.recent_load_s = 0.0
        self.recent_load_samples = 0
        self.speech_ms = 0
        self.gaps = 0
        self.translations: TranslationQueue | None = None

    def ms(self, samples: int) -> int:
        return self.offset_ms + samples // SAMPLES_PER_MS

    async def send(self, msg: Message) -> None:
        if isinstance(msg, Final | Translation):
            log_text("text", stream=self.id, seg=msg.seg, text=msg.text)
        async with self._send_lock:
            await self.conn.send(encode(msg))

    async def fail(self, code: str, message: str) -> NoReturn:
        """Fatal error: report it, close the stream and end it."""
        log("stream_error", stream=self.id, code=code, fatal=True)
        await self.send(Error(code=code, message=message, fatal=True))
        await self.send(Closed(reason="error"))
        raise StreamClosed

    async def negotiate(self) -> Start:
        while True:
            frame = await self.conn.recv()
            if isinstance(frame, bytes):
                await self.fail("protocol_violation", "Audio was sent before the ready message.")
            try:
                msg = decode(frame)
            except ProtocolError as exc:
                await self.fail("protocol_violation", f"Invalid start message: {exc}")
            if msg is not None:  # unknown message types are skipped
                break
        if not isinstance(msg, Start):
            await self.fail("protocol_violation", f"Expected start, got {msg.TYPE}.")
        if msg.protocol != PROTOCOL_VERSION:
            await self.fail(
                "unsupported_protocol",
                f"Protocol {msg.protocol} is not supported; this engine speaks {PROTOCOL_VERSION}.",
            )
        audio = msg.audio
        if (audio.encoding, audio.sample_rate, audio.channels) != (
            AUDIO_ENCODING,
            SAMPLE_RATE,
            CHANNELS,
        ):
            await self.fail(
                "unsupported_audio",
                f"Audio must be {AUDIO_ENCODING}, {SAMPLE_RATE} Hz, {CHANNELS} channel.",
            )
        if (msg.source_lang, msg.target_lang) not in LANGUAGE_PAIRS:
            pairs = ", ".join(f"{s} -> {t}" for s, t in sorted(LANGUAGE_PAIRS))
            await self.fail(
                "unsupported_language",
                f"{msg.source_lang} -> {msg.target_lang} is not offered; available: {pairs}.",
            )
        return msg

    async def run(self) -> None:
        try:
            start = await self.negotiate()
        except StreamClosed:
            return
        self.offset_ms = self.committed_ms = start.offset_ms
        self.transcriber = self.host.new_transcriber()
        self.translations = (
            TranslationQueue(self.host.translation, self.send, self.mt_times)
            if start.translate
            else None
        )
        await self.send(Ready(stream=self.id, engine=self.host.info()))
        log("stream_open", stream=self.id)
        receiver = asyncio.create_task(self._receive())
        ticker = asyncio.create_task(self._tick())
        reason = "disconnected"
        try:
            if await self._process():
                await self._finish()
                reason = "stopped"
        finally:
            receiver.cancel()
            ticker.cancel()
            if self.translations:
                self.translations.cancel()
            self._log_summary(reason)

    def _log_summary(self, reason: str) -> None:
        """One line per stream with counts and timings, never text."""
        audio_s = self.received / SAMPLE_RATE
        mt = self.translations
        log(
            "stream_closed",
            stream=self.id,
            reason=reason,
            audio_s=round(audio_s, 1),
            speech_s=round(self.speech_ms / 1000, 1),
            segments=self.seg,
            rtf=round(self.asr_total / audio_s, 3) if audio_s else None,
            asr=_percentiles_ms(self.asr_recent),
            mt=_percentiles_ms(mt.recent) if mt else {},
            failed_translations=mt.failures if mt else 0,
            gaps=self.gaps,
        )

    # Receiving -----------------------------------------------------------------------------

    def _add_audio(self, data: bytes) -> None:
        data = self.odd_byte + data
        whole = len(data) // 2 * 2
        self.odd_byte = data[whole:]
        if whole:
            self.input.append((self.received, data[:whole]))
            self.received += whole // 2
            self.queued += whole // 2
            # Shed the oldest audio; the processor reports the jump as a gap when it gets there.
            while self.queued > MAX_INPUT_SAMPLES:
                self.queued -= len(self.input.popleft()[1]) // 2
            self.input_ready.set()

    async def _receive(self) -> None:
        try:
            async for frame in self.conn:
                if isinstance(frame, bytes):
                    self._add_audio(frame)
                    continue
                try:
                    msg = decode(frame)
                except ProtocolError as exc:
                    await self.send(Error(code="invalid_message", message=str(exc), fatal=False))
                    continue
                if isinstance(msg, Stop):
                    self.stop_deadline = time.monotonic() + STOP_BUDGET_S
                    break
                if isinstance(msg, Start):
                    await self.send(
                        Error(code="unexpected_message", message="Already started.", fatal=False)
                    )
        except ConnectionClosed:
            pass
        self.input_done = True
        self.input_ready.set()

    # Processing ----------------------------------------------------------------------------

    async def _process(self) -> bool:
        """Process input until it ends; True after a stop, False when the client went away."""
        while True:
            if not self.input:
                if self.input_done:
                    return self.stop_deadline is not None
                self.input_ready.clear()
                await self.input_ready.wait()
                continue
            position, pcm = self.input.popleft()
            self.queued -= len(pcm) // 2
            if position != self.processed:
                await self._gap(position, "overload")
            audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0
            if vad := self.vad:
                heard = await self.host.run_asr(lambda a=audio, v=vad: v.push(a))
                await self._apply_heard(heard)
            else:
                await self._recognise(partial(self._push_poll, audio), len(audio))
            self.processed = position + len(audio)
            if self.stop_deadline and time.monotonic() > self.stop_deadline:
                return True

    async def _recognise(self, call: Callable[[], Hypothesis], samples: int) -> None:
        """Run a recognition call for this many new samples, and send what it found."""
        started = time.perf_counter()
        hypothesis = await self.host.run_asr(call)
        elapsed = time.perf_counter() - started
        self.asr_times.append(elapsed)
        self.asr_recent.append(elapsed)
        self.asr_total += elapsed
        self.recent_load.append((elapsed, samples))
        self.recent_load_s += elapsed
        self.recent_load_samples += samples
        while self.recent_load_samples > LOAD_WINDOW_SAMPLES:
            old_s, old_samples = self.recent_load.popleft()
            self.recent_load_s -= old_s
            self.recent_load_samples -= old_samples
        await self._apply(hypothesis)

    def _behind(self) -> bool:
        return self.received - self.processed > PARTIAL_LAG_MS * SAMPLES_PER_MS

    async def _voice(self, event: Voice) -> None:
        """Say that speech pauses, after the words up to there. An engine that is behind saves
        the extra recognition and sends no pause; the final follows as always."""
        if not event.speaking:
            if self._behind():
                return
            await self._recognise(self.transcriber.pause, 0)
        await self.send(Activity(speaking=event.speaking, at_ms=self.ms(event.at)))

    async def _apply_heard(self, events: list[Heard]) -> None:
        for event in events:
            if isinstance(event, Voice):
                await self._voice(event)
            elif isinstance(event, Speech):
                if not self._speaking:
                    self.utterance_start = event.start
                    self._speaking = True
                await self._recognise(partial(self._push_poll, event.audio), len(event.audio))
            else:
                if event.pause:
                    await self._end_utterance()
                    self._speaking = False
                self.committed_ms = max(self.committed_ms, self.ms(event.settled))

    async def _flush_recognition(self) -> None:
        if self.vad:
            await self._apply_heard(await self.host.run_asr(self.vad.finish))
        await self._end_utterance()
        if self.vad:
            self.committed_ms = max(self.committed_ms, self.ms(self.processed))

    async def _gap(self, resume_at: int, reason: str) -> None:
        """Audio from the processed position up to `resume_at` was dropped: end the utterance
        before it, report the gap and continue after it."""
        await self._flush_recognition()
        if self.host.vad_model:
            self.vad = self.host.vad_model.new_stream(resume_at)
            self._speaking = False
        self.gaps += 1
        log("stream_gap", stream=self.id, reason=reason)
        await self.send(
            Gap(start_ms=self.ms(self.processed), end_ms=self.ms(resume_at), reason=reason)
        )
        self.processed = self.utterance_start = resume_at
        self.committed_ms = max(self.committed_ms, self.ms(resume_at))

    def _push_poll(self, audio: FloatAudio) -> Hypothesis:
        self.transcriber.push(audio)
        return self.transcriber.poll()

    def _timeline(self, words: Sequence[Word]) -> list[Word]:
        base = self.ms(self.utterance_start)
        return [Word(w.text, base + w.start_ms, base + w.end_ms) for w in words]

    async def _apply(self, hypothesis: Hypothesis, end: bool = False) -> None:
        """Turn a hypothesis into final, translation and partial events."""
        closed = self.segmenter.add(self._timeline(hypothesis.confirmed))
        if end and (last := self.segmenter.flush()):
            closed.append(last)
        for segment in closed:
            self.committed_ms = max(self.committed_ms, segment.end_ms)
            self.seg += 1
            self.speech_ms += segment.end_ms - segment.start_ms
            await self.send(
                Final(
                    seg=self.seg,
                    start_ms=segment.start_ms,
                    end_ms=segment.end_ms,
                    text=segment.text,
                    committed_ms=self.committed_ms,
                )
            )
            if self.translations:
                self.translations.put(self.seg, segment.text)
        settled = self.ms(self.utterance_start) + hypothesis.settled_ms
        open_start = self.segmenter.open_start_ms()
        self.committed_ms = max(
            self.committed_ms, settled if open_start is None else min(settled, open_start)
        )
        now = time.monotonic()
        lagged = self._behind() and self.recent_load_s * SAMPLE_RATE > self.recent_load_samples
        if lagged and now - self.last_partial_at < LAGGED_PARTIAL_INTERVAL_S:
            return
        words = self.segmenter.words + self._timeline(hypothesis.tentative)
        if not words:
            return
        text = join(words)
        if self.last_partial == (self.seg + 1, text):
            return
        self.last_partial = (self.seg + 1, text)
        self.last_partial_at = now
        stable = len(self.segmenter.stable_text())
        await self.send(
            Partial(
                seg=self.seg + 1,
                start_ms=words[0].start_ms,
                end_ms=words[-1].end_ms,
                text=text,
                stable=stable,
            )
        )

    async def _end_utterance(self) -> None:
        hypothesis = await self.host.run_asr(self.transcriber.end_utterance)
        await self._apply(hypothesis, end=True)

    async def _finish(self) -> None:
        """Orderly stop: finalise the open segment, deliver translations, then close."""
        if self.input:  # the stop budget ran out before all audio was processed
            self.input.clear()
            await self._gap(self.received, "stop_timeout")
        else:
            await self._flush_recognition()
        if self.translations:
            assert self.stop_deadline is not None
            await self.translations.finish(self.stop_deadline - time.monotonic())
        await self._send_stats()
        await self.send(Closed(reason="stopped"))

    # Statistics ----------------------------------------------------------------------------

    async def _send_stats(self) -> None:
        await self.send(
            Stats(
                received_ms=self.ms(self.received),
                committed_ms=self.committed_ms,
                lag_ms=(self.received - self.processed) // SAMPLES_PER_MS,
                asr_ms=_mean_ms(self.asr_times),
                mt_ms=_mean_ms(self.mt_times),
            )
        )

    async def _tick(self) -> None:
        try:
            while True:
                await asyncio.sleep(STATS_INTERVAL_S)
                await self._send_stats()
        except ConnectionClosed:
            pass
