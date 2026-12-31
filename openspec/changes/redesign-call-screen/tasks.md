# Tasks: a call screen that can be read along

Each task is one slice that can be reviewed alone.
Automated checks run with `uv run pytest`; checks of the screen are the section "Call screen" of `docs/acceptance.md`, with the invented call.
Call text, names and notes are invented.

## 1. The screen

- [x] 1.1 Add the invented call, played through the page with the events and the timing of the app. Spec: `call-screen`. Accept: the page opened with `?demo` plays quick turns, a long explanation, each kind of warning, a late answer, lost sound, late words, a pause and a typed sentence.
- [x] 1.2 Tell the page when the words of a line began and whether a meaning is settled. Spec: `call-screen`. Accept: unit tests cover the beginning of the words of each side and a meaning that can still change.
- [x] 1.3 Show the call as one conversation of joined messages in the order of their beginning, with Vietnamese first for the client. Spec: `call-screen`. Accept: with the invented call at 440 by 760 points, once the call has that many, at least 4 whole messages are in view, and 6 in the middle case.
- [x] 1.4 Give the words to say one place of one size, with the message that they answer, and move earlier and late suggestions to their message. Spec: `call-screen`, `live-suggestions`. Accept: over the invented call the place does not move and its text does not change size or weight.
- [x] 1.5 Keep still what is read: room below the newest message, and a place that is kept when he scrolls back. Spec: `call-screen`. Accept: the conversation moves in fewer looks than on the old page with the same events, and text in view stands still for 25 seconds after scrolling up.
- [x] 1.6 Make the states plain and the controls quiet, in every window size and in both appearances. Spec: `call-screen`. Accept: no text overlaps at 340 by 760, 340 by 300, 900 by 380 and 1280 by 900 points, and the lowest contrast of a text is at least 4.5 to 1 in the light and in the dark appearance.

## 2. Documents

- [x] 2.1 Describe the new screen and the invented call in the guide, add the section "Call screen" to the acceptance list, map every scenario, and change the three sentences of `add-live-app` that described the old screen. Spec: `call-screen`, `live-app`, `live-suggestions`. Accept: `uv run pytest tests/unit/test_traceability.py` passes.

## 3. Proof on the Mac

- [ ] 3.1 Go through the section "Call screen" of `docs/acceptance.md` in a test call with the app. Spec: `call-screen`. Accept: the filled-in list is in a comment of the pull request, and every failed item has an issue.
