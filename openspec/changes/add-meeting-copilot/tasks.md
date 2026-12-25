# Tasks: meeting copilot

Each group is one pull request.
After group 1 the order is 3, 4, 5, 2, 6, 7, 8.
Groups 3 to 5 give a version that can be tried in a real call with the microphone and final segments that exist today; group 2 then makes it faster and shows a silent microphone.
Real models and real audio never run in CI; the results of those runs are stated in the pull request as totals.
Scenarios, notes and expected answers are invented.

## 1. Scenarios and scoring, with the prototype as baseline

- [x] 1.1 Add the scenario format (speakers, text, pauses, notes, labelled moments with the parts an answer must cover, silent stretches) and its loader, and extend `tests/unit/test_traceability.py` so that every scenario of this change is mapped to a test, a checklist item or the open task that will cover it. Spec: `data-privacy`. Accept: unit tests reject a file without the statement that it is invented, a moment without parts, and overlapping labels.
- [x] 1.2 Write at least 12 development scenarios (interview, client call, stand-up, price negotiation, small talk, monologue, multi-part questions, self-answered questions, misheard terms, spoken injection, loudspeaker echo, contradiction with notes) and at least 4 held-out ones, committed before any tuning. Spec: `suggestion-timing`. Accept: the loader accepts all; a report of the set lists minutes, moments and silent stretches; the runner refuses the held-out set without its explicit option and notes each such run.
- [x] 1.3 Implement text replay with simulated recognition (delay, partial text, fragments, errors) and the scoring: precision, recall, suggestions per 10 minutes, latency percentiles, words, figures without a source. Spec: `suggestion-timing`, `suggestion-content`. Accept: unit tests with a scripted system give exact scores for perfect, silent, late, too talkative and inventing behaviour.
- [x] 1.4 Implement the blind judge for coverage and invented claims (random order, no system names). Accept: tests with a stub model show that names and order are hidden and that a malformed judgement is reported instead of counted.
- [x] 1.5 Reproduce the prototype's prompt and timing rules with invented names and record the baseline on the development scenarios. Accept: a unit test shows its timing (1.3 s after the last fragment, no display rules); the baseline totals and the number of model requests are in `docs/evaluation.md`.

## 2. Hearing both sides, and knowing when they stop

- [x] 2.1 Add the `activity` event to the protocol and the early decode at a pause to the engine. Spec: `interpretation-stream`. Accept: contract tests cover pause, short pause without closing the segment, and an old client; the protocol document is generated again; on the Mac, `li eval run` shows the time to the pause event, and word error rate and final latency no worse than before within the limits of `li eval check`.
- [x] 2.2 Add `audiotap --mic`, use it for `MicSource`, and remove the Python microphone input. Spec: `audio-capture`. Accept: tests with a fake helper cover restart after a device change with a gap, the permission message, and that nothing is opened while the microphone is off; on the Mac, frames arrive from the real device.
- [x] 2.3 Implement the microphone health and show it in the caption status line. Spec: `audio-capture`. Accept: unit tests with a fake clock cover no data, digital silence, too quiet, stopped in mid-session, not heard yet and heard, each within its time limit.

## 3. Models and privacy

- [x] 3.1 Add the model interface with the `openai`, `anthropic` and `command` kinds, the configuration, cancellation, and keys from the environment. Spec: `text-model-access`. Accept: tests against local stub servers and a stub command cover streaming, cancellation, errors, time limits, a dead process, a missing key and a command without a recipient; no key appears in any message or log.
- [x] 3.2 Add the opt-in with the named recipient, `li copilot check`, the hourly limit and the counters. Spec: `text-model-access`, `data-privacy`. Accept: tests show that nothing is sent before agreement, that another recipient asks again, that a loopback model needs none, and that the limit stops automatic requests only.
- [x] 3.3 Update README, `openspec/config.yaml` (its privacy sentence), `docs/configuration.md` and `scripts/check_privacy.py`. Spec: `data-privacy`. Accept: tests of the script cover the agreed host, an unexpected host and a provider without agreement.

## 4. The right moment and the right words

- [x] 4.1 Implement turns from both sides, including echo recognition. Spec: `suggestion-timing`, `meeting-context`. Accept: unit tests cover every turn and echo scenario of the specs, and the fallback without activity events.
- [x] 4.2 Implement the gate, the request, the reading of the answer, and the checks. Spec: `suggestion-timing`, `suggestion-content`. Accept: unit tests cover every kind of rejection, equal numbers written differently, private figures and safe lines.
- [x] 4.3 Implement early requests, the hold and the display rules, and connect them as a session sink that cannot disturb captions, with the counters in `metrics.json`. Spec: `suggestion-timing`, `suggestion-display`, `data-privacy`. Accept: a session with the copilot off contacts no model; the privacy check passes for a session with a model on this Mac and fails for an undeclared destination of a command; tests with a fake clock and a scripted model cover each transition of the state machine; an end-to-end test with a failing and with a stalled model shows unchanged captions and transcript.
- [x] 4.4 Measure latency first, then tune on the development scenarios. Accept: the pull request states precision, recall, latency p50 and p95, words and requests for one cloud and one local model beside the baseline, and which levers of design D3 were used.

## 5. Suggestion window and hotkeys

- [x] 5.1 Implement the suggestion panel attached to the captions, with reserved space for the gist, the recipient and the microphone state. Spec: `suggestion-display`. Accept: offscreen tests measure that English text and captions do not move, that 30 words fit at every font size on 1280 by 800, and the contrast on black and white backgrounds.
- [x] 5.2 Implement the hotkeys, "help me now" with alternatives, "what did they just ask" and dismiss, with entries in the menu. Spec: `suggestion-display`. Accept: tests cover a taken hotkey, repeated requests and the 0.5 second limit with stored text.
- [ ] 5.3 Implement "say this in English" with an input panel that does not activate the application. Spec: `suggestion-display`, `suggestion-content`. Accept: on an idle Mac, a check with a full-screen application in front shows that keys reach the input panel only while it is open and the application stays in front.
- [ ] 5.4 Look at the result. Accept: screenshots with invented text in the pull request show a light and a dark background, the longest text, a small screen and a full-screen application, each checked for alignment, clipping and overlap.

## 6. Notes, terms and call memory

- [x] 6.1 Implement notes folders with Markdown, text, Word and PDF, private sections, the size limit, `li context list`, `li context new`, `li context check`, and the choice in the menu. Spec: `meeting-context`, `suggestion-content`. Accept: tests cover each file type, an unreadable file, a folder over the limit, and that nothing is written outside the data directory.
- [x] 6.2 Implement terms and the correction of misheard ones. Spec: `meeting-context`. Accept: tests cover listed mishearings, similar sound, and at least 50 ordinary sentences that must stay unchanged; the transcript keeps the recognised text.
- [x] 6.3 Implement the memory of the call with its size limit. Spec: `meeting-context`. Accept: tests cover a fact from 40 minutes earlier, an answered question that returns, and a constant request size over a simulated session of three hours.
- [x] 6.4 Score again on the development scenarios. Accept: the pull request compares the totals with group 4; the scenarios with notes, contradiction and misheard terms are listed one by one.

## 7. Recap and follow-up

- [ ] 7.1 Implement the recap with checked sources, `li recap <session>`, the entry in the menu, and deletion with the session. Spec: `meeting-recap`. Accept: tests with a stub model cover an invalid source, a figure without support, an empty call, a failing model and a long transcript processed in parts.
- [ ] 7.2 Implement the follow-up draft from checked points, with an entry to copy it. Spec: `meeting-recap`. Accept: tests show that private figures and points without a source never reach the draft; the recaps of all development scenarios are read by hand, and the pull request states how many points were right, wrong and missing.

## 8. Proof and user guide

- [ ] 8.1 Replay all scenarios as speech at real time through engine, model and window, and the held-out set once. Spec: `suggestion-timing`, `suggestion-content`. Accept: the report states every number required by the specs for one cloud and one local model beside the baseline; every shown suggestion of the held-out set is read by hand for invented facts; each missed limit is named.
- [ ] 8.2 Replay scenarios through the real capture helper with the speaker output muted, and check the real microphone path. Spec: `audio-capture`. Accept: suggestions appear from captured audio on an idle Mac without audible sound; what needs a person speaking is listed in `docs/acceptance.md`.
- [ ] 8.3 Run a session of 60 minutes with the copilot on. Accept: client and engine memory grow by less than 5 percent over the last 40 minutes, latency in the last 10 minutes is within the limits, and caption latency stays within the limits of `live-captions`.
- [ ] 8.4 Write the user guide: preparing notes, headphones, choosing a model and what it receives, consent of the other side, hotkeys, recap, and what to do when a state is red. Accept: the documentation test runs the commands that need no hardware; every scenario of this change is mapped in `docs/traceability.md`.

## Workflow follow-up

- Archive `add-mvp-live-interpreter` before this change, because this change modifies requirements that it defines.
- Archive this change after a real call has confirmed it.
- Keep the prototype until then.
