# Spec traceability of the call screen

This file maps every scenario in `openspec/changes/redesign-call-screen/specs/` to the automated tests that check it, or to a section of the manual checklist [acceptance.md](acceptance.md).
`tests/unit/test_traceability.py` fails when a scenario has no entry or when a cited test does not exist.
The page is not run by the automated tests, so most scenarios are checked with the invented call, which needs no call and no model.

## call-screen

| Scenario | Covered by |
| --- | --- |
| Quick turns | acceptance: Call screen |
| Own words are recognised late | `tests/unit/test_live_app.py::test_the_page_is_told_when_the_words_of_each_side_began`; acceptance: Call screen |
| Long explanation | acceptance: Call screen |
| Earlier message | acceptance: Call screen |
| Meaning is still coming | `tests/unit/test_live_app.py::test_a_meaning_that_can_still_change_is_marked`; `tests/unit/test_live_app.py::test_a_meaning_is_settled_when_the_end_brings_only_a_mark`; acceptance: Call screen |
| Meaning did not come | acceptance: Call screen |
| New suggestion | acceptance: Call screen |
| Words are over | acceptance: Call screen |
| Warning | acceptance: Call screen |
| Words are being prepared | acceptance: Call screen |
| Suggestions of an earlier message | acceptance: Call screen |
| Client goes on speaking | acceptance: Call screen |
| Reading back | acceptance: Call screen |
| Call is paused | acceptance: Call screen |
| Before the first words | acceptance: Call screen |
| Narrow window | acceptance: Call screen |
| Low and wide window | acceptance: Call screen |
| Invented call | acceptance: Call screen |
