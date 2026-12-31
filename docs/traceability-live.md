# Spec traceability of the live app

This file maps every scenario in `openspec/changes/add-live-app/specs/` to the automated tests that check it, or to a section of the manual checklist [acceptance.md](acceptance.md).
`tests/unit/test_traceability.py` fails when a scenario has no entry or when a cited test does not exist.
[traceability.md](traceability.md) and [traceability-copilot.md](traceability-copilot.md) do the same for the earlier changes, and [traceability-call-screen.md](traceability-call-screen.md) for the screen during a call.

## data-privacy

| Scenario | Covered by |
| --- | --- |
| Call with the live app | `tests/unit/test_copilot_models.py::test_agreement_is_needed_once_per_recipient_and_never_for_this_mac`; acceptance: Live app |

## live-app

| Scenario | Covered by |
| --- | --- |
| Pause and go on | acceptance: Live app |
| Call is stopped | acceptance: Live app |
| Call in full screen | acceptance: Live app |
| Client says a sentence | `tests/unit/test_live_app.py::test_the_client_is_shown_with_the_meaning` |
| Newest words are heard by the second recognition first | `tests/unit/test_live_app.py::test_words_of_the_second_recognition_come_sooner_and_are_shown_once` |
| Words come late | `tests/unit/test_live_app.py::test_late_words_are_said_and_taken_back` |
| Headset is connected during the call | acceptance: Live app |
| Client is heard only by the microphone | `tests/unit/test_live_app.py::test_a_client_who_is_heard_only_by_the_microphone_is_told_and_still_helped`; acceptance: Live app |
| Sound comes back | `tests/unit/test_live_app.py::test_the_warning_goes_when_the_sound_is_back` |
| User speaks for a long time | `tests/unit/test_live_app.py::test_his_own_long_answer_is_not_taken_for_the_client` |
| Call through loudspeakers | `tests/unit/test_live_app.py::test_the_client_in_the_microphone_is_not_shown_twice`; acceptance: Live app |
| First call | `tests/unit/test_copilot_models.py::test_agreement_is_needed_once_per_recipient_and_never_for_this_mac`; acceptance: Live app |
| Window is closed during a call | acceptance: Live app |
| Session in the terminal | `tests/e2e/test_headless.py::test_headless_fast_run_prints_captions` |
| Settings of the old window | `tests/unit/test_config.py::test_invalid_files_give_clear_errors` |

## live-suggestions

| Scenario | Covered by |
| --- | --- |
| Client tells a story | `tests/unit/test_copilot_coach.py::test_with_always_a_story_gets_words_too` |
| Remark after an open question | `tests/unit/test_copilot_coach.py::test_a_remark_does_not_take_the_place_of_an_open_answer` |
| Question right after the user's own answer | `tests/unit/test_copilot_coach.py::test_a_question_right_after_his_answer_is_answered` |
| Answer comes too late | `tests/unit/test_copilot_coach.py::test_an_answer_that_comes_too_late_steps_aside` |
| Question is recognised early | `tests/unit/test_copilot_coach.py::test_an_answer_that_was_ready_early_is_shown_when_he_stops_and_then_checked` |
| Last words change the question | `tests/unit/test_copilot_coach.py::test_an_early_answer_is_not_shown_when_the_last_words_turn_it_around` |
| Whole question needs another answer | `tests/unit/test_copilot_coach.py::test_an_early_answer_gives_way_when_the_whole_question_needs_another_one` |
| Another way to say it | `tests/unit/test_copilot_coach.py::test_help_answers_a_statement_and_again_gives_other_ways` |
| Hotkey in the call application | acceptance: Live app |
| User types a Vietnamese sentence | `tests/unit/test_copilot_coach.py::test_his_own_words_are_put_into_english_with_his_figures` |
