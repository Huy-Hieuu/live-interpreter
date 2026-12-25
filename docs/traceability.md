# Spec traceability

This file maps every scenario in `openspec/changes/add-mvp-live-interpreter/specs/` to the automated tests that check it, or to a section of the manual checklist [acceptance.md](acceptance.md).
`tests/unit/test_traceability.py` fails when a scenario has no entry, when an entry names a scenario that no longer exists, or when a cited test or checklist section is missing.
Tests marked `real_model` or `real_capture` need the models or the Mac's audio and are run by hand, as listed in the checklist.

## audio-capture

| Scenario | Covered by |
| --- | --- |
| Any playing audio is captured | `tests/e2e/test_audiotap.py::test_helper_captures_what_plays`; acceptance: Capture |
| The user keeps hearing the audio | `tests/e2e/test_audiotap.py::test_helper_captures_what_plays`; acceptance: Meeting applications |
| Video in a browser tab | acceptance: Capture |
| Desktop meeting application | acceptance: Meeting applications |
| Only the chosen application is captured | `tests/unit/test_capture.py::test_application_source_taps_the_bundle`; acceptance: Capture |
| Chosen application is not running | `tests/unit/test_capture.py::test_application_not_running_or_ambiguous`; `tests/e2e/test_app_controller.py::test_a_source_that_cannot_start_is_reported` |
| Microphone switched on | `tests/unit/test_capture.py::test_system_and_microphone_share_the_session_timeline`; acceptance: Meeting applications |
| Microphone off by default | `tests/unit/test_capture.py::test_audio_library_is_not_loaded_when_the_microphone_is_off`; `tests/unit/test_doctor.py::test_microphone_is_checked_only_when_on` |
| Device uses another sample rate | `tests/e2e/test_audiotap.py::test_helper_captures_what_plays`; acceptance: Capture |
| Two sources on one timeline | `tests/unit/test_capture.py::test_system_and_microphone_share_the_session_timeline` |
| System audio permission denied | `tests/unit/test_capture.py::test_permission_error_names_the_setting`; `tests/e2e/test_app_controller.py::test_a_source_that_cannot_start_is_reported` |
| Stream delivers only silence | `tests/unit/test_capture.py::test_digital_silence_warns_once`; `tests/unit/test_capture.py::test_sound_before_the_limit_prevents_the_warning` |
| Headphones connected during a session | `tests/unit/test_capture.py::test_restarts_the_helper_and_continues_the_timeline`; acceptance: Capture |
| Capture mechanism crashes | `tests/unit/test_capture.py::test_restarts_the_helper_and_continues_the_timeline`; `tests/unit/test_link.py::test_lost_input_is_a_gap_and_a_new_stream` |
| File replay at real-time pace | `tests/unit/test_file_source.py::test_real_time_pace_takes_the_file_duration`; `tests/e2e/test_headless.py::test_real_time_run_lasts_as_long_as_the_file` |
| File replay as fast as possible | `tests/unit/test_file_source.py::test_fast_mode_positions_do_not_depend_on_the_clock`; `tests/e2e/test_headless.py::test_headless_fast_run_prints_captions` |

## backend-selection

| Scenario | Covered by |
| --- | --- |
| Switch from local to GPU server | `tests/unit/test_engine_pool.py::test_preferred_endpoint_ready_is_used`; acceptance: Failover |
| Same engine program on both machines | `tests/e2e/test_mac_profile.py::test_headless_file_prints_the_public_sample_text`; `tests/e2e/test_gpu_profile.py::test_gpu_profile_prints_the_public_sample_text`; acceptance: Measurements |
| Preferred endpoint is ready | `tests/unit/test_engine_pool.py::test_preferred_endpoint_ready_is_used` |
| Preferred endpoint is unreachable | `tests/unit/test_engine_pool.py::test_unreachable_slow_or_loading_preferred_endpoint_falls_back`; `tests/e2e/test_headless.py::test_dead_first_endpoint_falls_back_to_the_second` |
| Only one endpoint configured | `tests/unit/test_engine_pool.py::test_only_a_local_endpoint_asks_no_other_machine` |
| Local engine started on demand | `tests/e2e/test_headless.py::test_headless_fast_run_prints_captions`; `tests/unit/test_engine_pool.py::test_only_a_local_endpoint_asks_no_other_machine` |
| Local engine crashes | `tests/e2e/test_failover.py::test_crashed_local_engine_is_restarted`; `tests/unit/test_engine_pool.py::test_crashed_local_engine_is_restarted_three_times` |
| GPU server becomes unreachable | `tests/e2e/test_failover.py::test_engine_killed_mid_sentence_fails_over_without_losing_or_repeating_speech`; acceptance: Failover |
| Engine stops responding | `tests/e2e/test_failover.py::test_frozen_engine_fails_over_after_ten_seconds` |
| Engine killed in the middle of a sentence | `tests/e2e/test_failover.py::test_engine_killed_mid_sentence_fails_over_without_losing_or_repeating_speech`; `tests/unit/test_link.py::test_failed_stream_replays_from_the_committed_position` |
| Outage longer than the replay limit | `tests/unit/test_link.py::test_outage_keeps_the_last_60_seconds` |
| All endpoints down for a short time | `tests/unit/test_link.py::test_outage_keeps_the_last_60_seconds`; `tests/unit/test_engine_pool.py::test_all_endpoints_down_keeps_trying_until_one_is_back`; acceptance: Failover |
| Preferred endpoint comes back | `tests/unit/test_engine_pool.py::test_failover_sticks_to_the_fallback_and_the_next_session_starts_over`; acceptance: Failover |
| Transcript after a failover | `tests/e2e/test_failover.py::test_engine_killed_mid_sentence_fails_over_without_losing_or_repeating_speech`; `tests/unit/test_transcript_export.py::test_json_matches_golden_and_is_valid` |

## data-privacy

| Scenario | Covered by |
| --- | --- |
| Session with the default configuration | `tests/e2e/test_privacy_script.py::test_a_local_session_talks_only_to_loopback_and_writes_no_audio`; acceptance: Measurements |
| Session with a GPU server | acceptance: Measurements |
| Offline session with the local engine | `tests/e2e/test_mac_profile.py::test_headless_file_prints_the_public_sample_text`; acceptance: Measurements |
| Files after a session | `tests/e2e/test_privacy_script.py::test_a_local_session_talks_only_to_loopback_and_writes_no_audio`; `tests/e2e/test_privacy_script.py::test_audio_files_are_found_by_name_and_by_content`; acceptance: Measurements |
| Stream ended | `tests/contract/test_load.py::test_logs_summarise_streams_without_text`; acceptance: Measurements |
| Default logging | `tests/e2e/test_privacy_logs.py::test_default_settings_keep_session_words_out_of_metrics_and_logs`; `tests/contract/test_load.py::test_logs_summarise_streams_without_text` |
| Debug option switched on | `tests/e2e/test_privacy_logs.py::test_debug_option_logs_text_after_a_warning` |
| Application in use | `tests/e2e/test_privacy_script.py::test_a_local_session_talks_only_to_loopback_and_writes_no_audio`; acceptance: Measurements |
| Default engine start | `tests/contract/test_negotiation.py::test_default_listen_address_is_loopback`; `tests/e2e/test_gpu_scripts.py::test_engine_starts_on_loopback_with_a_token_and_stops` |
| Audio file added by mistake | `tests/unit/test_repo_hygiene.py::test_audio_file_fails_and_is_named` |
| Evaluation data is fetched | `tests/unit/test_eval_fetch.py::test_fetch_reuses_files_and_matches_references`; `tests/unit/test_eval_fetch.py::test_fetch_rejects_corrupt_download_before_publishing` |

## interpretation-stream

| Scenario | Covered by |
| --- | --- |
| Stream accepted | `tests/contract/test_negotiation.py::test_accepted_start` |
| Unsupported protocol version | `tests/contract/test_negotiation.py::test_unsupported_protocol` |
| Unsupported language pair | `tests/contract/test_negotiation.py::test_unsupported_language` |
| Chunks of different sizes | `tests/contract/test_stream.py::test_equal_finals_for_20_ms_and_500_ms_chunks` |
| Audio before ready | `tests/contract/test_negotiation.py::test_audio_before_ready` |
| Partial text grows while someone speaks | `tests/contract/test_stream.py::test_partials_replace_and_keep_their_stable_prefix` |
| Stable prefix does not change | `tests/contract/test_stream.py::test_partials_replace_and_keep_their_stable_prefix` |
| Segment is finalised | `tests/contract/test_stream.py::test_one_final_per_segment_consecutive_and_ordered`; `tests/contract/test_stream.py::test_partials_replace_and_keep_their_stable_prefix` |
| Segments are ordered | `tests/contract/test_stream.py::test_one_final_per_segment_consecutive_and_ordered` |
| Translation follows its segment | `tests/contract/test_stream.py::test_translation_follows_its_final_in_order` |
| Words arrive before the whole translation | `tests/contract/test_translation.py::test_ordered_translations_failures_within_the_limit_and_recovery`; `tests/unit/test_mt_openai.py::test_words_are_shown_as_they_arrive` |
| Translation fails | `tests/contract/test_translation.py::test_ordered_translations_failures_within_the_limit_and_recovery`; `tests/contract/test_translation.py::test_engine_starts_without_the_translation_server_and_recovers` |
| Offset is applied | `tests/contract/test_stream.py::test_timestamps_use_the_offset` |
| Faster than real time input | `tests/contract/test_stream.py::test_faster_than_real_time_input_keeps_audio_time` |
| Committed position advances through silence | `tests/contract/test_stream.py::test_committed_position_never_decreases_and_follows_finals`; `tests/contract/test_stream.py::test_stats_every_5_seconds_during_silence` |
| Committed position follows finals | `tests/contract/test_stream.py::test_committed_position_never_decreases_and_follows_finals` |
| Stop in the middle of a sentence | `tests/contract/test_stream.py::test_stop_in_the_middle_of_a_sentence` |
| Non-fatal error | `tests/contract/test_negotiation.py::test_non_fatal_error_keeps_the_stream_open` |
| Fatal error | `tests/contract/test_negotiation.py::test_unsupported_protocol`; `tests/contract/test_negotiation.py::test_audio_before_ready` |
| Statistics during silence | `tests/contract/test_stream.py::test_stats_every_5_seconds_during_silence` |
| Engine sheds load | `tests/contract/test_load.py::test_overload_drops_oldest_audio_with_an_exact_gap` |
| Engine still loading models | `tests/contract/test_negotiation.py::test_health_loading_then_ready` |
| Engine ready | `tests/contract/test_negotiation.py::test_health_ready` |
| Two streams with different audio | `tests/contract/test_load.py::test_concurrent_streams_are_isolated` |
| Missing secret | `tests/contract/test_negotiation.py::test_missing_or_wrong_token_is_refused` |
| Unsafe start refused | `tests/contract/test_negotiation.py::test_non_loopback_without_token_refuses_to_start` |
| Contract suite against both profiles | acceptance: Measurements |

## live-captions

| Scenario | Covered by |
| --- | --- |
| Video or meeting in full screen | `tests/unit/test_captions_window.py::test_window_stays_on_top_without_taking_focus`; acceptance: Caption window |
| Focus stays with the other application | `tests/unit/test_captions_window.py::test_window_stays_on_top_without_taking_focus` |
| Translation arrives | `tests/unit/test_captions_model.py::test_translation_arrives_as_the_newest_caption` |
| Translation grows word by word | `tests/unit/test_captions_model.py::test_translation_grows_word_by_word_until_it_is_complete` |
| Window is full | `tests/unit/test_captions_model.py::test_window_full_drops_the_oldest_and_keeps_the_rest` |
| Original text shown live | `tests/unit/test_captions_model.py::test_original_shown_live_with_partial_text_marked`; `tests/unit/test_captions_window.py::test_window_renders_the_view_model` |
| Original text hidden | `tests/unit/test_captions_model.py::test_original_hidden_shows_only_vietnamese` |
| Partial text is revised | `tests/unit/test_captions_model.py::test_partial_revised_in_place_leaves_captions_above_unchanged` |
| Newest caption does not fit | `tests/unit/test_captions_window.py::test_newest_caption_is_in_view_and_shown_text_moves_only_for_it` |
| Translation failed | `tests/unit/test_captions_model.py::test_translation_failed_shows_the_original_marked`; `tests/unit/test_captions_window.py::test_caption_html_escapes_text_and_marks_missing_translations` |
| Default sources | `tests/unit/test_captions_model.py::test_default_sources_hide_the_microphone_but_the_transcript_keeps_it` |
| Position remembered | `tests/unit/test_captions_window.py::test_settings_round_trip_between_runs`; acceptance: Caption window |
| Start from the menu | `tests/e2e/test_app_controller.py::test_session_started_and_stopped_from_the_menu_is_listed_and_opens`; `tests/unit/test_menu.py::test_each_menu_action_calls_the_controller`; acceptance: Menu bar app |
| Stop from the menu | `tests/unit/test_menu.py::test_each_menu_action_calls_the_controller`; `tests/e2e/test_app_controller.py::test_session_started_and_stopped_from_the_menu_is_listed_and_opens`; acceptance: Menu bar app |
| Engine connection lost | `tests/e2e/test_failover.py::test_engine_killed_mid_sentence_fails_over_without_losing_or_repeating_speech`; `tests/unit/test_captions_model.py::test_status_after_connection_loss`; acceptance: Failover |
| Latency measured end to end | `tests/unit/test_evaluation.py::test_replay_through_the_client_times_the_captions`; `tests/unit/test_evaluation.py::test_check_caption_latency_of_client_replays`; acceptance: Measurements |

## session-history

| Scenario | Covered by |
| --- | --- |
| Several sessions saved | `tests/unit/test_history_commands.py::test_list_is_newest_first_with_details` |
| No sessions yet | `tests/unit/test_history_commands.py::test_empty_list_is_not_an_error` |
| Open by identifier | `tests/unit/test_history_commands.py::test_show_prints_original_and_translation`; `tests/unit/test_history_commands.py::test_open_hands_the_markdown_file_to_the_default_application` |
| Unknown identifier | `tests/unit/test_history_commands.py::test_unknown_identifier_is_reported_and_nothing_changes` |
| Open the last session from the menu | `tests/unit/test_menu.py::test_each_menu_action_calls_the_controller`; `tests/e2e/test_app_controller.py::test_session_started_and_stopped_from_the_menu_is_listed_and_opens`; acceptance: Menu bar app |
| Title changed | `tests/unit/test_history_commands.py::test_rename_shows_in_list_and_exports` |
| Deletion confirmed | `tests/unit/test_history_commands.py::test_delete_asks_and_keeps_everything_without_confirmation`; `tests/unit/test_history_commands.py::test_delete_with_yes_does_not_ask` |
| Deletion not confirmed | `tests/unit/test_history_commands.py::test_delete_asks_and_keeps_everything_without_confirmation` |
| Session recovered after a crash | `tests/unit/test_history_commands.py::test_list_is_newest_first_with_details`; `tests/unit/test_transcript_recovery.py::test_live_session_is_left_alone_and_crashed_one_is_recovered` |

## session-transcript

| Scenario | Covered by |
| --- | --- |
| Session started and stopped | `tests/unit/test_transcript_journal.py::test_session_directory_is_created_with_the_first_segment`; `tests/unit/test_history_commands.py::test_list_is_newest_first_with_details` |
| Session without a title | `tests/unit/test_transcript_journal.py::test_session_identifier_and_default_title` |
| Translated segment | `tests/e2e/test_session_store.py::test_headless_run_saves_both_exports`; `tests/unit/test_transcript_export.py::test_json_matches_golden_and_is_valid` |
| Segment without translation | `tests/unit/test_transcript_export.py::test_markdown_matches_golden`; `tests/unit/test_transcript_export.py::test_json_matches_golden_and_is_valid` |
| Meeting with the microphone on | `tests/unit/test_captions_model.py::test_default_sources_hide_the_microphone_but_the_transcript_keeps_it`; acceptance: Meeting applications |
| Video without the microphone | `tests/e2e/test_session_store.py::test_headless_run_saves_both_exports`; acceptance: Capture |
| Interleaved sources | `tests/unit/test_transcript_export.py::test_both_exports_hold_the_same_segments_in_the_same_order`; `tests/unit/test_transcript_export.py::test_markdown_matches_golden` |
| Application killed during a session | `tests/e2e/test_session_store.py::test_killed_client_leaves_a_recoverable_session`; `tests/unit/test_transcript_journal.py::test_torn_last_line_is_ignored_and_repaired` |
| Unfinished session is completed | `tests/e2e/test_session_store.py::test_killed_client_leaves_a_recoverable_session`; `tests/unit/test_transcript_recovery.py::test_live_session_is_left_alone_and_crashed_one_is_recovered` |
| Session stopped before any speech | `tests/e2e/test_session_store.py::test_silent_run_leaves_no_directory`; `tests/unit/test_transcript_journal.py::test_session_without_segments_leaves_nothing` |
| Readable transcript | `tests/unit/test_transcript_export.py::test_markdown_matches_golden` |
| Machine-readable transcript | `tests/unit/test_transcript_export.py::test_json_matches_golden_and_is_valid`; `tests/unit/test_transcript_export.py::test_documented_example_is_valid` |
| Both exports agree | `tests/unit/test_transcript_export.py::test_both_exports_hold_the_same_segments_in_the_same_order` |
| Audio lost during a session | `tests/unit/test_transcript_export.py::test_markdown_matches_golden`; `tests/unit/test_transcript_export.py::test_json_matches_golden_and_is_valid`; `tests/unit/test_link.py::test_outage_keeps_the_last_60_seconds` |
| Regenerate after a title change | `tests/unit/test_history_commands.py::test_rename_shows_in_list_and_exports`; `tests/unit/test_transcript_export.py::test_export_command_regenerates_files_and_reports_unknown_ids` |
| Default location | `tests/unit/test_config.py::test_defaults_without_a_file` |
| Custom location | `tests/e2e/test_session_store.py::test_headless_run_saves_both_exports` |

## speech-recognition

| Scenario | Covered by |
| --- | --- |
| Text appears during speech | `tests/contract/test_stream.py::test_partials_replace_and_keep_their_stable_prefix`; `tests/unit/test_local_agreement.py::test_two_agreeing_decodes_confirm_and_confirmed_words_never_change`; acceptance: Measurements |
| Punctuated output | acceptance: Capture |
| Sentence end closes a segment | `tests/unit/test_segmenter.py::test_sentence_cuts_immediately_and_pause_flushes_only_the_open_segment` |
| Abbreviation inside a sentence | `tests/unit/test_segmenter.py::test_abbreviations_do_not_end_a_sentence` |
| Pause closes a segment | `tests/unit/test_vad.py::test_pause_requires_600_ms_of_inactive_frames`; `tests/unit/test_segmenter.py::test_sentence_cuts_immediately_and_pause_flushes_only_the_open_segment` |
| Long speech without sentence end | `tests/unit/test_segmenter.py::test_length_limit_cuts_at_last_clause_without_breaking_the_stable_prefix`; `tests/unit/test_segmenter.py::test_arbitrary_batches_and_cuts_preserve_the_word_sequence` |
| Silence | `tests/unit/test_vad.py::test_silero_silence_and_tone_advance_committed_position` |
| Music without speech | `tests/unit/test_vad.py::test_silero_silence_and_tone_advance_committed_position`; `tests/unit/test_evaluation.py::test_check_reports_each_exceeded_limit`; acceptance: Measurements |
| Continuous speech split into segments | `tests/unit/test_segmenter.py::test_arbitrary_batches_and_cuts_preserve_the_word_sequence`; `tests/unit/test_local_agreement.py::test_window_stays_bounded_without_losing_or_repeating_words` |
| Timestamps match known utterance positions | `tests/unit/test_evaluation.py::test_score_assigns_finals_to_known_utterances`; `tests/contract/test_stream.py::test_timestamps_use_the_offset`; acceptance: Measurements |
| Latency measured on the evaluation set | `tests/unit/test_evaluation.py::test_score_assigns_finals_to_known_utterances`; `tests/unit/test_evaluation.py::test_check_reports_each_exceeded_limit`; acceptance: Measurements |
| Accuracy measured on the evaluation set | `tests/unit/test_evaluation.py::test_word_error_rate_uses_standard_english_normalisation`; `tests/unit/test_evaluation.py::test_check_reports_regression_over_one_point`; acceptance: Measurements |
| Three hour stream | `tests/e2e/test_soak_script.py::test_short_soak_reports_latency_memory_and_the_journal`; `tests/contract/test_load.py::test_four_hour_session_memory_stops_growing`; acceptance: Measurements |
| Engine temporarily too slow | `tests/contract/test_load.py::test_lag_reduces_partials_without_losing_finals` |

## translation

| Scenario | Covered by |
| --- | --- |
| Sentence is translated | `tests/contract/test_stream.py::test_translation_follows_its_final_in_order`; `tests/contract/test_translation.py::test_ordered_translations_failures_within_the_limit_and_recovery`; acceptance: Capture |
| Output is translation only | `tests/unit/test_mt_openai.py::test_clean_removes_quotes_preambles_and_notes` |
| Idiom in recognised speech | `tests/unit/test_evaluation.py::test_run_case_reports_each_problem`; acceptance: Measurements |
| Numbers and names are kept | `tests/unit/test_evaluation.py::test_missing_facts`; `tests/unit/test_evaluation.py::test_run_case_reports_each_problem`; acceptance: Measurements |
| Very short segment | `tests/unit/test_evaluation.py::test_run_case_reports_each_problem`; acceptance: Measurements |
| Sentence split over two segments | `tests/unit/test_evaluation.py::test_run_case_reports_each_problem`; `tests/unit/test_evaluation.py::test_repeats_detects_a_repeated_first_part`; acceptance: Measurements |
| Consistent term | acceptance: Capture |
| Latency measured on the evaluation set | `tests/unit/test_evaluation.py::test_score_joins_translations_per_utterance_and_times_them`; `tests/unit/test_evaluation.py::test_check_translation_quality_latency_and_baseline`; acceptance: Measurements |
| Long silence | `tests/unit/test_mt_openai.py::test_model_is_kept_loaded_while_nobody_speaks` |
| Quality measured on the evaluation set | `tests/unit/test_evaluation.py::test_chrf_rewards_matching_translations`; `tests/unit/test_evaluation.py::test_check_translation_quality_latency_and_baseline`; acceptance: Measurements |
| Translation has begun when the time limit ends | `tests/unit/test_mt_openai.py::test_translation_that_has_begun_may_finish_within_the_hard_limit`; `tests/unit/test_mt_openai.py::test_an_answer_that_has_begun_is_read_until_the_hard_limit` |
| Translation has begun but does not end | `tests/unit/test_mt_openai.py::test_translation_that_has_begun_may_finish_within_the_hard_limit`; `tests/unit/test_mt_openai.py::test_an_answer_that_has_begun_is_read_until_the_hard_limit` |
| Translation model stops answering | `tests/contract/test_translation.py::test_ordered_translations_failures_within_the_limit_and_recovery`; `tests/unit/test_mt_openai.py::test_failures_become_failed_translations` |
| Translation model recovers | `tests/contract/test_translation.py::test_ordered_translations_failures_within_the_limit_and_recovery`; `tests/contract/test_translation.py::test_engine_starts_without_the_translation_server_and_recovers` |
| Translation model not running at start-up | `tests/contract/test_translation.py::test_engine_starts_without_the_translation_server_and_recovers` |
