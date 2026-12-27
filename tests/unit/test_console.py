"""What a session prints in the terminal."""

import io

from live_interpreter.client.headless import ConsolePrinter
from live_interpreter.protocol import Final, Translation


def test_a_missing_translation_is_marked_with_its_reason() -> None:
    out = io.StringIO()
    printer = ConsolePrinter(out, io.StringIO())
    printer.on_event(
        "system", Final(seg=3, start_ms=0, end_ms=900, text="Good morning.", committed_ms=900)
    )
    printer.on_event("system", Translation(seg=3, text=None, error="timeout"))
    said, missing = out.getvalue().splitlines()
    assert said.startswith("final #3") and said.endswith("Good morning.")
    assert missing == "translation #3 [system] (not translated: timeout)"
