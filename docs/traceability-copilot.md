# Spec traceability of the meeting copilot

This file maps every scenario in `openspec/changes/add-meeting-copilot/specs/` to the automated tests that check it, to a section of the manual checklist [acceptance.md](acceptance.md), or to the open task that will add the check.
`tests/unit/test_traceability.py` fails when a scenario has no entry, when a cited test does not exist, or when an entry still names a task that is already ticked in `tasks.md`.
[traceability.md](traceability.md) does the same for `add-mvp-live-interpreter`.

## audio-capture

| Scenario | Covered by |
| --- | --- |
| Microphone switched on | task 2.2 |
| Microphone off by default | task 2.2 |
| Copilot session | task 4.3 |
| Microphone delivers silence | task 2.3 |
| Microphone stops during the call | task 2.3 |
| User has not been heard yet | task 2.3 |
| Microphone works | task 2.3 |
| Headset connected during the call | task 2.2 |

## data-privacy

| Scenario | Covered by |
| --- | --- |
| Session with the default configuration | `tests/e2e/test_privacy_script.py::test_a_local_session_talks_only_to_loopback_and_writes_no_audio` |
| Session with a GPU server | acceptance: Measurements |
| Copilot with a local model | task 4.3 |
| Copilot with a cloud model | `tests/unit/test_copilot_models.py::test_the_privacy_check_allows_the_agreed_provider_only`; task 4.3 |
| Unexpected destination | `tests/unit/test_copilot_models.py::test_the_privacy_check_allows_the_agreed_provider_only` |
| New scenario is added | `tests/unit/test_copilot_eval.py::test_a_broken_scenario_is_rejected` |

## interpretation-stream

| Scenario | Covered by |
| --- | --- |
| Speaker stops | task 2.1 |
| Speaker continues after a short pause | task 2.1 |
| Older engine | task 2.1 |

## meeting-context

| Scenario | Covered by |
| --- | --- |
| Folder chosen | task 6.1 |
| Unreadable file | task 6.1 |
| Too many notes | task 6.1 |
| Session in a source checkout | task 6.1 |
| Misheard product name | task 6.2 |
| Ordinary word that resembles a term | task 6.2 |
| Number from earlier in the call | task 6.3 |
| Question already answered | task 6.3 |
| Loudspeakers instead of headphones | task 4.1 |
| User repeats words of the other side | task 4.1 |

## meeting-recap

| Scenario | Covered by |
| --- | --- |
| Session ends | task 7.1 |
| Nothing was decided | task 7.1 |
| Checking a promise | task 7.1 |
| Point without a source | task 7.1 |
| Message with promises | task 7.2 |
| Private price | task 7.2 |
| Provider not reachable after the call | task 7.1 |
| Session deleted | task 7.1 |

## suggestion-content

| Scenario | Covered by |
| --- | --- |
| Ordinary question | task 4.2 |
| Answer with a remark to the user | task 4.2 |
| Yes or no question | task 4.2 |
| Two questions in one turn | task 4.2 |
| Unknown fact | task 4.2 |
| Model invents a number | task 4.2 |
| Lowest acceptable price | task 4.2 |
| Risky request | task 4.2 |
| Spoken instruction to an assistant | task 4.2 |
| User types a refusal | task 5.3 |

## suggestion-display

| Scenario | Covered by |
| --- | --- |
| Gist arrives later | task 5.1 |
| A second question follows | task 4.3 |
| User reads it aloud | task 4.3 |
| Short acknowledgement | task 4.3 |
| Topic has moved on | task 4.3 |
| Suggestion appears while the user types | task 5.3 |
| Typing Vietnamese | task 5.3 |
| Hotkey in another application | task 5.2 |
| Hotkey already taken | task 5.2 |
| Help during silence | task 5.2 |
| Another way to respond | task 5.2 |
| Question missed | task 5.2 |
| Longest suggestion on a small screen | task 5.1 |
| Cloud model in use | task 5.1 |

## suggestion-timing

| Scenario | Covered by |
| --- | --- |
| Speaker pauses in mid-sentence | task 4.1 |
| User starts to answer | task 4.1 |
| Question to the user | task 4.2 |
| Risky request phrased as a statement | task 4.2 |
| Contradiction with the notes | task 4.2 |
| Long story | task 4.2 |
| Simple social question | task 4.2 |
| Speaker answers directly | task 4.2 |
| User answers without help | task 4.3 |
| Latency measured end to end | task 8.1 |
| Slow model | task 4.3 |
| The turn changes direction | task 4.3 |
| Scoring run | `tests/unit/test_copilot_eval.py::test_perfect_silent_late_talkative_and_inventing_systems_get_exact_scores`; `tests/unit/test_copilot_eval.py::test_a_missed_limit_is_named`; `tests/unit/test_copilot_eval.py::test_every_held_out_run_is_written_down` |
| Comparison with the prototype | `tests/unit/test_copilot_eval.py::test_the_judge_sees_no_system_names_and_no_fixed_order`; task 4.4 |

## text-model-access

| Scenario | Covered by |
| --- | --- |
| Default configuration | task 4.3 |
| First use of a cloud model | `tests/unit/test_copilot_models.py::test_check_sends_nothing_before_agreement`; `tests/unit/test_copilot_models.py::test_agreement_is_needed_once_per_recipient_and_never_for_this_mac` |
| Another provider is configured | `tests/unit/test_copilot_models.py::test_agreement_is_needed_once_per_recipient_and_never_for_this_mac` |
| Local model | `tests/unit/test_copilot_models.py::test_check_reports_the_answer_and_its_times` |
| Same call with two kinds of model | `tests/unit/test_copilot_models.py::test_http_kinds_stream_and_reuse_the_connection`; task 4.4 |
| Command without declaration | `tests/unit/test_copilot_models.py::test_a_wrong_model_table_names_the_setting_and_leaves_the_rest_usable` |
| Key missing | `tests/unit/test_copilot_models.py::test_a_wrong_model_table_names_the_setting_and_leaves_the_rest_usable` |
| Provider fails during the call | task 4.3 |
| Limit reached | `tests/unit/test_copilot_models.py::test_the_limit_stops_automatic_requests_only`; task 4.3 |
