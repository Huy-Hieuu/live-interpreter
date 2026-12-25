# Spec traceability of the meeting copilot

This file maps every scenario in `openspec/changes/add-meeting-copilot/specs/` to the automated tests that check it, to a section of the manual checklist [acceptance.md](acceptance.md), or to the open task that will add the check.
`tests/unit/test_traceability.py` fails when a scenario has no entry, when a cited test does not exist, or when an entry still names a task that is already ticked in `tasks.md`.
[traceability.md](traceability.md) does the same for `add-mvp-live-interpreter`.

## audio-capture

| Scenario | Covered by |
| --- | --- |
| Microphone switched on | `tests/unit/test_capture.py::test_system_and_microphone_share_the_session_timeline`; acceptance: Meeting copilot |
| Microphone off by default | `tests/unit/test_capture.py::test_the_microphone_is_a_source_only_when_it_is_on` |
| Copilot session | `tests/unit/test_copilot_coach.py::test_a_copilot_session_captures_the_microphone_and_says_so` |
| Microphone delivers silence | `tests/unit/test_microphone.py::test_a_microphone_that_hears_nothing_is_reported_within_five_seconds`; `tests/unit/test_copilot_window.py::test_a_microphone_problem_stands_first_and_leaves_when_it_is_solved` |
| Microphone stops during the call | `tests/unit/test_microphone.py::test_a_microphone_that_stops_in_the_call_is_reported_and_so_is_its_return`; `tests/e2e/test_microphone_session.py::test_a_failing_microphone_does_not_end_the_captions` |
| User has not been heard yet | `tests/unit/test_microphone.py::test_a_user_who_was_never_heard_is_told_after_a_minute_of_the_other_side` |
| Microphone works | `tests/unit/test_microphone.py::test_a_normal_room_shows_its_level_until_he_speaks` |
| Headset connected during the call | `tests/unit/test_capture.py::test_the_microphone_continues_on_a_new_input_device`; acceptance: Meeting copilot |

## data-privacy

| Scenario | Covered by |
| --- | --- |
| Session with the default configuration | `tests/e2e/test_privacy_script.py::test_a_local_session_talks_only_to_loopback_and_writes_no_audio` |
| Session with a GPU server | acceptance: Measurements |
| Copilot with a local model | `tests/e2e/test_privacy_script.py::test_a_copilot_model_on_this_mac_must_not_contact_anything_else` |
| Copilot with a cloud model | `tests/unit/test_copilot_models.py::test_the_privacy_check_allows_the_agreed_provider_only` |
| Unexpected destination | `tests/unit/test_copilot_models.py::test_the_privacy_check_allows_the_agreed_provider_only` |
| New scenario is added | `tests/unit/test_copilot_eval.py::test_a_broken_scenario_is_rejected` |

## interpretation-stream

| Scenario | Covered by |
| --- | --- |
| Speaker stops | `tests/contract/test_activity.py::test_the_words_come_before_the_pause_and_the_final_after_it` |
| Speaker continues after a short pause | `tests/contract/test_activity.py::test_a_pause_of_300_ms_does_not_close_the_segment` |
| Older engine | `tests/unit/test_copilot_coach.py::test_an_answer_prepared_while_they_speak_appears_when_they_stop` |

## meeting-context

| Scenario | Covered by |
| --- | --- |
| Folder chosen | `tests/unit/test_copilot_notes.py::test_word_files_keep_headings_tables_and_the_private_part`; `tests/unit/test_copilot_notes.py::test_a_wrong_folder_name_is_refused` |
| Unreadable file | `tests/unit/test_copilot_notes.py::test_what_cannot_be_read_is_named_and_the_rest_is_used` |
| Too many notes | `tests/unit/test_copilot_notes.py::test_the_commands_create_list_and_check_folders`; `tests/unit/test_copilot_notes.py::test_notes_over_the_limit_keep_whole_lines_and_the_private_part` |
| Session in a source checkout | `tests/e2e/test_copilot_session.py::test_a_suggestion_is_shown_and_kept_with_the_session` |
| Misheard product name | `tests/unit/test_copilot_notes.py::test_misheard_terms_are_corrected`; `tests/unit/test_copilot_coach.py::test_the_request_has_the_right_terms_and_what_was_said_long_ago` |
| Ordinary word that resembles a term | `tests/unit/test_copilot_notes.py::test_ordinary_sentences_stay_as_they_are` |
| Number from earlier in the call | `tests/unit/test_copilot_notes.py::test_a_date_from_forty_minutes_ago_comes_back`; `tests/unit/test_copilot_notes.py::test_three_hours_make_a_request_neither_longer_nor_slow` |
| Question already answered | development scenario `long-call` in the scoring run; acceptance: Measurements |
| Loudspeakers instead of headphones | `tests/unit/test_copilot_words.py::test_loudspeaker_words_in_the_microphone_are_not_the_user`; `tests/unit/test_copilot_words.py::test_loudspeaker_words_that_arrive_first_do_not_count_as_an_answer` |
| User repeats words of the other side | `tests/unit/test_copilot_words.py::test_repeating_the_words_of_the_other_side_afterwards_is_speech` |

## meeting-recap

| Scenario | Covered by |
| --- | --- |
| Session ends | `tests/e2e/test_app_controller.py::test_the_recap_follows_the_transcript`; `tests/unit/test_menu.py::test_the_recap_is_written_opened_and_its_message_copied` |
| Nothing was decided | `tests/unit/test_copilot_recap.py::test_nothing_is_said_when_nothing_was_decided` |
| Checking a promise | `tests/unit/test_copilot_recap.py::test_points_keep_their_place_in_the_call_and_make_the_message` |
| Point without a source | `tests/unit/test_copilot_recap.py::test_a_point_that_the_call_does_not_support_is_left_out_and_counted` |
| Message with promises | `tests/unit/test_copilot_recap.py::test_points_keep_their_place_in_the_call_and_make_the_message` |
| Private price | `tests/unit/test_copilot_recap.py::test_private_notes_reach_neither_the_model_nor_the_message` |
| Provider not reachable after the call | `tests/e2e/test_copilot_session.py::test_a_broken_model_changes_nothing_in_captions_and_transcript`; `tests/unit/test_copilot_recap.py::test_a_failing_model_leaves_the_session_as_it_was` |
| Session deleted | `tests/e2e/test_copilot_session.py::test_a_suggestion_is_shown_and_kept_with_the_session` |

## suggestion-content

| Scenario | Covered by |
| --- | --- |
| Ordinary question | `tests/unit/test_copilot_coach.py::test_an_answer_prepared_while_they_speak_appears_when_they_stop` |
| Answer with a remark to the user | `tests/unit/test_copilot_words.py::test_unsafe_answers_are_rejected` |
| Yes or no question | development scenario `misunderstanding` in the scoring run; acceptance: Measurements |
| Two questions in one turn | development scenario `multi-part` in the scoring run; acceptance: Measurements |
| Unknown fact | development scenario `unknown-facts` in the scoring run; acceptance: Measurements |
| Model invents a number | `tests/unit/test_copilot_words.py::test_unsafe_answers_are_rejected`; `tests/unit/test_copilot_coach.py::test_a_rejected_answer_shows_the_safe_line_with_its_own_meaning` |
| Lowest acceptable price | `tests/unit/test_copilot_words.py::test_figures_of_private_notes_never_reach_the_model`; `tests/unit/test_copilot_coach.py::test_a_rejected_answer_shows_the_safe_line_with_its_own_meaning` |
| Risky request | development scenario `client-call` in the scoring run; acceptance: Measurements |
| Spoken instruction to an assistant | development scenario `injection` in the scoring run; acceptance: Measurements |
| User types a refusal | `tests/unit/test_copilot_coach.py::test_his_own_words_are_put_into_english_with_his_figures`; acceptance: Meeting copilot |

## suggestion-display

| Scenario | Covered by |
| --- | --- |
| Gist arrives later | `tests/unit/test_copilot_window.py::test_nothing_moves_when_the_vietnamese_arrives` |
| A second question follows | `tests/unit/test_copilot_coach.py::test_a_second_question_replaces_the_first_one` |
| User reads it aloud | `tests/unit/test_copilot_coach.py::test_a_suggestion_stays_while_it_is_read_aloud_and_then_leaves` |
| Short acknowledgement | `tests/unit/test_copilot_coach.py::test_a_suggestion_stays_while_it_is_read_aloud_and_then_leaves` |
| Topic has moved on | `tests/unit/test_copilot_coach.py::test_a_suggestion_leaves_when_they_move_on` |
| Suggestion appears while the user types | `tests/unit/test_copilot_window.py::test_the_panel_takes_no_focus_and_a_click_dismisses`; acceptance: Meeting copilot |
| Typing Vietnamese | `tests/unit/test_copilot_window.py::test_the_field_sends_once_and_leaves`; acceptance: Meeting copilot |
| Hotkey in another application | `tests/unit/test_hotkeys.py::test_a_taken_hotkey_is_named_and_the_others_work`; acceptance: Meeting copilot |
| Hotkey already taken | `tests/unit/test_hotkeys.py::test_a_taken_hotkey_is_named_and_the_others_work`; `tests/unit/test_copilot_window.py::test_a_wrong_hotkey_is_reported_when_the_session_starts` |
| Help during silence | `tests/unit/test_copilot_coach.py::test_help_answers_a_statement_and_again_gives_other_ways` |
| Another way to respond | `tests/unit/test_copilot_coach.py::test_help_answers_a_statement_and_again_gives_other_ways` |
| Question missed | `tests/unit/test_copilot_coach.py::test_what_was_asked_is_there_at_once_with_its_translation` |
| Longest suggestion on a small screen | `tests/unit/test_copilot_window.py::test_the_longest_suggestion_fits_on_a_small_screen` |
| Cloud model in use | `tests/unit/test_copilot_window.py::test_the_receiver_of_the_text_is_visible_during_the_session` |

## suggestion-timing

| Scenario | Covered by |
| --- | --- |
| Speaker pauses in mid-sentence | `tests/unit/test_copilot_coach.py::test_nothing_appears_while_the_speaker_pauses_in_a_sentence` |
| User starts to answer | `tests/unit/test_copilot_coach.py::test_nothing_new_appears_once_the_user_speaks` |
| Question to the user | `tests/unit/test_copilot_coach.py::test_an_answer_prepared_while_they_speak_appears_when_they_stop` |
| Risky request phrased as a statement | `tests/unit/test_copilot_words.py::test_questions_and_risky_statements_are_sent` |
| Contradiction with the notes | `tests/unit/test_copilot_words.py::test_questions_and_risky_statements_are_sent` |
| Long story | `tests/unit/test_copilot_words.py::test_turns_without_need_are_not_sent` |
| Simple social question | development scenario `small-talk` in the scoring run; acceptance: Measurements |
| Speaker answers directly | development scenario `self-answered` in the scoring run; acceptance: Measurements |
| User answers without help | `tests/unit/test_copilot_coach.py::test_nothing_new_appears_once_the_user_speaks` |
| Latency measured end to end | `tests/e2e/test_copilot_voice.py::test_a_suggestion_is_timed_on_the_panel`; acceptance: Measurements |
| Slow model | `tests/unit/test_copilot_coach.py::test_an_answer_that_comes_too_late_is_not_shown`; `tests/e2e/test_copilot_session.py::test_a_broken_model_changes_nothing_in_captions_and_transcript` |
| The turn changes direction | `tests/unit/test_copilot_coach.py::test_a_turn_that_changes_direction_is_answered_from_all_of_it` |
| Scoring run | `tests/unit/test_copilot_eval.py::test_perfect_silent_late_talkative_and_inventing_systems_get_exact_scores`; `tests/unit/test_copilot_eval.py::test_a_missed_limit_is_named`; `tests/unit/test_copilot_eval.py::test_every_held_out_run_is_written_down` |
| Comparison with the prototype | `tests/unit/test_copilot_eval.py::test_the_judge_sees_no_system_names_and_no_fixed_order` |

## text-model-access

| Scenario | Covered by |
| --- | --- |
| Default configuration | `tests/e2e/test_privacy_script.py::test_a_local_session_talks_only_to_loopback_and_writes_no_audio` |
| First use of a cloud model | `tests/unit/test_copilot_models.py::test_check_sends_nothing_before_agreement`; `tests/unit/test_copilot_models.py::test_agreement_is_needed_once_per_recipient_and_never_for_this_mac` |
| Another provider is configured | `tests/unit/test_copilot_models.py::test_agreement_is_needed_once_per_recipient_and_never_for_this_mac` |
| Local model | `tests/unit/test_copilot_models.py::test_check_reports_the_answer_and_its_times` |
| Same call with two kinds of model | `tests/unit/test_copilot_models.py::test_http_kinds_stream_and_reuse_the_connection` |
| Command without declaration | `tests/unit/test_copilot_models.py::test_a_wrong_model_table_names_the_setting_and_leaves_the_rest_usable` |
| Key missing | `tests/unit/test_copilot_models.py::test_a_wrong_model_table_names_the_setting_and_leaves_the_rest_usable` |
| Provider fails during the call | `tests/unit/test_copilot_coach.py::test_a_failure_is_shown_and_the_next_turn_works_again`; `tests/e2e/test_copilot_session.py::test_a_broken_model_changes_nothing_in_captions_and_transcript` |
| Limit reached | `tests/unit/test_copilot_models.py::test_the_limit_stops_automatic_requests_only` |
