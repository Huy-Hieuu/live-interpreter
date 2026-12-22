from random import Random

from live_interpreter.engine.pipeline.segmenter import MAX_SEGMENT_MS, Segment, Segmenter
from live_interpreter.engine.ports import Word


def test_sentence_cuts_immediately_and_pause_flushes_only_the_open_segment() -> None:
    segmenter = Segmenter()
    closed = segmenter.add([Word("Go!", 120, 380), Word("Next", 420, 710)])
    assert closed == [Segment(120, 380, "Go!")]
    assert segmenter.flush() == Segment(420, 710, "Next")
    assert segmenter.flush() is None


def test_abbreviations_do_not_end_a_sentence() -> None:
    text = "Dr. Smith met J. K. Rowling at 3 p.m. in the U.S. office. Is that so? No. Fine."
    segmenter = Segmenter()
    words = [Word(f" {w}", i * 300, i * 300 + 250) for i, w in enumerate(text.split())]
    assert [s.text for s in segmenter.add(words)] == [
        "Dr. Smith met J. K. Rowling at 3 p.m. in the U.S. office.",
        "Is that so?",
        "No.",
        "Fine.",
    ]
    assert not segmenter.add([Word("At", 9000, 9100), Word("5", 9100, 9200)])
    assert not segmenter.add([Word("p.m.", 9200, 9500)])
    assert segmenter.flush() == Segment(9000, 9500, "At 5 p.m.")  # the pause closes it


def test_length_limit_cuts_at_last_clause_without_breaking_the_stable_prefix() -> None:
    segmenter = Segmenter()
    assert not segmenter.add(
        [Word("First,", 0, 4000), Word("second;", 4000, 8000), Word("then", 8000, 14_000)]
    )
    assert segmenter.stable_text() == "First, second;"
    closed = segmenter.add([Word("third.", 14_000, 15_500)])
    assert closed == [
        Segment(0, 8000, "First, second;"),
        Segment(8000, 15_500, "then third."),
    ]


def test_arbitrary_batches_and_cuts_preserve_the_word_sequence() -> None:
    random = Random(5520)
    for _ in range(60):
        segmenter = Segmenter()
        end = 0
        words = []
        for index in range(100):
            start = end + random.randrange(150)
            end = start + random.randrange(20, 1100)
            punctuation = random.choice([""] * 18 + [",", ";", ".", "?"])
            words.append(Word(f"w{index}{punctuation}", start, end))
        finals = []
        cursor = 0
        while cursor < len(words):
            count = random.randrange(1, 20)
            finals.extend(segmenter.add(words[cursor : cursor + count]))
            cursor += count
            if random.random() < 0.1 and (final := segmenter.flush()):
                finals.append(final)
        if final := segmenter.flush():
            finals.append(final)
        assert " ".join(final.text for final in finals).split() == [w.text for w in words]
        assert all(final.end_ms - final.start_ms <= MAX_SEGMENT_MS for final in finals)
        assert all(a.end_ms <= b.start_ms for a, b in zip(finals, finals[1:], strict=False))
