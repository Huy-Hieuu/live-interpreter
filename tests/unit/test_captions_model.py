"""The caption view model: every live-captions scenario that needs no pixels."""

from live_interpreter.client.session import SessionSink, TranscriptRecorder
from live_interpreter.client.status import Status
from live_interpreter.client.ui.captions_model import CaptionLine, CaptionsModel
from live_interpreter.protocol import Final, Partial, Translation, TranslationDelta


def final(seg: int, text: str) -> Final:
    return Final(seg=seg, start_ms=seg * 1000, end_ms=seg * 1000 + 900, text=text, committed_ms=0)


def partial(seg: int, text: str, stable: int = 0) -> Partial:
    return Partial(seg=seg, start_ms=seg * 1000, end_ms=seg * 1000 + 500, text=text, stable=stable)


def spoken(model: SessionSink, seg: int, source: str = "system") -> None:
    model.on_event(source, final(seg, f"english {seg}"))
    model.on_event(source, Translation(seg=seg, text=f"viet {seg}"))


def texts(model: CaptionsModel) -> list[str]:
    return [line.text for line in model.view()]


def test_translation_arrives_as_the_newest_caption() -> None:
    shown: list[int] = []
    model = CaptionsModel(on_shown=shown.append)
    spoken(model, 1)
    model.on_event("system", final(2, "english 2"))
    assert texts(model) == ["viet 1"]  # without the original, a caption waits for Vietnamese
    model.on_event("system", Translation(seg=2, text="viet 2"))
    assert texts(model) == ["viet 1", "viet 2"]
    assert shown == [1, 2]


def test_translation_grows_word_by_word_until_it_is_complete() -> None:
    shown: list[int] = []
    model = CaptionsModel(on_shown=shown.append)
    model.on_event("system", final(1, "english 1"))
    model.on_event("system", TranslationDelta(seg=1, text="Xin"))
    model.on_event("system", TranslationDelta(seg=1, text=" chào"))
    assert texts(model) == ["Xin chào"] and shown == []
    model.on_event("system", Translation(seg=1, text="Xin chào mọi người."))
    model.on_event("system", TranslationDelta(seg=1, text=" late"))
    assert texts(model) == ["Xin chào mọi người."] and shown == [1]


def test_translation_that_fails_after_some_words_shows_the_original() -> None:
    model = CaptionsModel()
    model.on_event("system", final(1, "english 1"))
    model.on_event("system", TranslationDelta(seg=1, text="Xin"))
    model.on_event("system", Translation(seg=1, error="timeout"))
    assert model.view() == [CaptionLine("english 1", untranslated=True)]


def test_window_full_drops_the_oldest_and_keeps_the_rest() -> None:
    model = CaptionsModel(lines=3)
    for seg in (1, 2, 3):
        spoken(model, seg)
    before = model.view()
    spoken(model, 4)
    after = model.view()
    assert texts(model) == ["viet 2", "viet 3", "viet 4"]
    assert after[:2] == before[1:]


def test_full_window_keeps_three_translations_while_the_next_one_is_pending() -> None:
    model = CaptionsModel(lines=3)
    for seg in (1, 2, 3):
        spoken(model, seg)
    model.on_event("system", final(4, "english 4"))
    assert texts(model) == ["viet 1", "viet 2", "viet 3"]


def test_original_shown_live_with_partial_text_marked() -> None:
    model = CaptionsModel(show_original=True)
    spoken(model, 1)
    model.on_event("system", partial(2, "and then we", stable=4))
    assert model.view() == [
        CaptionLine("viet 1", original="english 1"),
        CaptionLine("and then we", partial=True, stable=4),
    ]
    model.on_event("system", final(2, "english 2"))
    # the final replaces the partial; its translation is still pending
    assert model.view()[-1] == CaptionLine("", original="english 2")


def test_original_hidden_shows_only_vietnamese() -> None:
    model = CaptionsModel(show_original=True)
    spoken(model, 1)
    model.on_event("system", partial(2, "and then"))
    model.set_show_original(False)
    assert model.view() == [CaptionLine("viet 1")]


def test_partial_revised_in_place_leaves_captions_above_unchanged() -> None:
    model = CaptionsModel(show_original=True)
    spoken(model, 1)
    spoken(model, 2)
    model.on_event("system", partial(3, "we should ship", stable=3))
    before = model.view()
    model.on_event("system", partial(3, "we should shift the date", stable=10))
    after = model.view()
    assert after[:2] == before[:2]
    assert len(after) == len(before)
    assert after[2] == CaptionLine("we should shift the date", partial=True, stable=10)


def test_translation_failed_shows_the_original_marked() -> None:
    model = CaptionsModel()
    shown: list[int] = []
    model.on_shown = shown.append
    model.on_event("system", final(1, "english 1"))
    model.on_event("system", Translation(seg=1, error="timeout"))
    assert model.view() == [CaptionLine("english 1", untranslated=True)]
    assert shown == [1]


def test_default_sources_hide_the_microphone_but_the_transcript_keeps_it() -> None:
    class Writer:
        def __init__(self) -> None:
            self.records: list[object] = []

        def append(self, record: object) -> None:
            self.records.append(record)

    writer = Writer()
    recorder = TranscriptRecorder(writer)  # type: ignore[arg-type]
    model = CaptionsModel(show_original=True)
    for sink in (model, recorder):
        spoken(sink, 1, "system")
        sink.on_event("mic", partial(2, "my answer"))
        spoken(sink, 2, "mic")
    assert texts(model) == ["viet 1"]
    assert [getattr(r, "source", None) for r in writer.records[::2]] == ["system", "mic"]
    model.set_show_mic(True)
    assert texts(model) == ["viet 1", "viet 2"]


def test_status_after_connection_loss() -> None:
    model = CaptionsModel()
    model.on_state(Status("live", "gpu"))
    assert model.status.describe() == "live on gpu"
    model.on_state(Status("reconnecting", "gpu"))
    assert model.status.describe() == "reconnecting: engine gpu lost"
    model.on_state(Status("live", "local", fallback=True))
    assert model.status.describe() == "live on local (fallback)"


def test_changes_are_announced() -> None:
    changes: list[None] = []
    model = CaptionsModel(on_change=lambda: changes.append(None))
    spoken(model, 1)
    model.on_state(Status("stopped"))
    assert len(changes) == 3
