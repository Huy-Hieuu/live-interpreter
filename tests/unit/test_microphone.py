"""Whether the microphone hears the user, judged with a clock of its own."""

import math
from array import array

import pytest

from live_interpreter.client.audio.mic import (
    HEARD,
    NO_SIGNAL,
    QUIET,
    SILENT,
    UNHEARD,
    MicState,
)
from live_interpreter.client.audio.source import Frame
from live_interpreter.client.session import MicMonitor
from live_interpreter.client.status import Status
from live_interpreter.protocol import Final


def sound(amplitude: int) -> bytes:
    return array("h", [round(amplitude * math.sin(i / 3)) for i in range(1600)]).tobytes()


SPEECH, ROOM, HUM, ZERO = sound(4000), sound(400), sound(8), bytes(3200)


class Call:
    """A session with a microphone, one step of 100 ms after the other."""

    def __init__(self) -> None:
        self.now = 100.0
        self.states: list[MicState] = []
        self.monitor = MicMonitor(self.states.append, lambda: self.now)
        self.monitor.on_state(Status("live", "local"))

    def hears(self, pcm: bytes | None, seconds: float) -> MicState:
        for _ in range(round(seconds * 10)):
            self.now += 0.1
            if pcm is not None:
                self.monitor.on_frame(Frame("mic", 0, pcm))
            self.monitor.check()
        return self.states[-1]

    def says(self, source: str, text: str, start_s: float, end_s: float) -> None:
        start, end = round(start_s * 1000), round(end_s * 1000)
        msg = Final(seg=1, start_ms=start, end_ms=end, text=text, committed_ms=end)
        self.monitor.on_event(source, msg)
        self.monitor.check()


@pytest.mark.parametrize(
    ("pcm", "state"), [(None, NO_SIGNAL), (ZERO, SILENT), (HUM, QUIET)], ids=["none", "zero", "hum"]
)
def test_a_microphone_that_hears_nothing_is_reported_within_five_seconds(
    pcm: bytes | None, state: MicState
) -> None:
    call = Call()
    assert not call.hears(pcm, 4.5).warning
    assert call.hears(pcm, 0.7) == state


def test_a_normal_room_shows_its_level_until_he_speaks() -> None:
    call = Call()
    assert call.hears(ROOM, 8).text == "microphone ▮▯▯▯▯ say a few words"
    assert call.hears(SPEECH, 0.5).text == "microphone ▮▮▮▮▯ say a few words"
    call.says("mic", "Hello, can you hear me?", 8, 9)
    assert call.states[-1] == HEARD
    assert call.hears(HUM, 20) == HEARD  # a headset without noise between his words


@pytest.mark.parametrize(("pcm", "state"), [(None, NO_SIGNAL), (ZERO, SILENT)])
def test_a_microphone_that_stops_in_the_call_is_reported_and_so_is_its_return(
    pcm: bytes | None, state: MicState
) -> None:
    call = Call()
    call.hears(ROOM, 6)
    call.says("mic", "Hello, can you hear me?", 5, 6)
    assert call.hears(pcm, 4.5) == HEARD
    assert call.hears(pcm, 0.7) == state
    assert call.hears(ROOM, 0.1) == HEARD


def test_a_user_who_was_never_heard_is_told_after_a_minute_of_the_other_side() -> None:
    call = Call()
    call.hears(ROOM, 6)
    call.says("system", "We had a very busy week in the shop.", 0, 40)
    assert not call.states[-1].warning
    call.says("mic", "We had a very busy week in the shop.", 0.2, 40.2)  # from the loudspeakers
    call.says("system", "So let us talk about the plan.", 41, 62)
    assert call.states[-1] == UNHEARD
    call.says("mic", "Yes, I have the plan here.", 63, 65)
    assert call.states[-1] == HEARD


def test_waiting_for_an_engine_is_no_microphone_problem() -> None:
    states: list[MicState] = []
    monitor = MicMonitor(states.append, lambda: 0.0)
    monitor.on_state(Status("starting"))
    monitor.check()
    assert states == []
