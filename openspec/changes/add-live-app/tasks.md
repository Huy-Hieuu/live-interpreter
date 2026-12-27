# Tasks: live app for client calls

Each task is one slice that can be reviewed alone.
Automated checks run with `uv run pytest`; checks on the Mac are the section "Live app" of `docs/acceptance.md`.
Call text, names and notes are invented.

## 1. The app

- [x] 1.1 Add the native app with capture of both sides, recognition on the Mac, the window and the phases of a call, and `li app [NOTES]`, which builds, installs and opens it. Spec: `live-app`. Accept: `li app` opens the window, and Start, Pause, Resume and Stop change the phase that is shown.
- [x] 1.2 Add the brain that translates the client's words, removes echo and keeps the transcript. Spec: `live-app`. Accept: unit tests with a scripted model cover the meaning and a sentence that arrives from both sides.
- [x] 1.3 Notice lost sound, connect it again, and help from the microphone until it is back. Spec: `live-app`. Accept: unit tests cover lost sound, its return, late words, and a long answer of the user that is no loss.
- [x] 1.4 Ask for the agreement before the first call and send text only to the agreed providers. Spec: `live-app`, `data-privacy`. Accept: a unit test shows that one agreement is needed for each provider.

## 2. Words to say

- [x] 2.1 Offer words for every turn, and keep late and older ones in the list. Spec: `live-suggestions`. Accept: unit tests cover a story, a remark after a question, and an answer that comes too late.
- [x] 2.2 Prepare answers before the client stops, and check them against the whole turn. Spec: `live-suggestions`. Accept: unit tests cover an early answer that fits, one that is turned around by the last words, and one that is replaced.
- [x] 2.3 Add another way to answer and English for a typed Vietnamese sentence, with their hotkeys. Spec: `live-suggestions`. Accept: unit tests cover both requests.

## 3. One user interface

- [x] 3.1 Remove the old windows, their settings, tests, dependency and measurements, and update the documents and the two open changes. Spec: `live-app`. Accept: a search finds no trace of the old window in code, tests and guides; a unit test shows that an old settings section is named in the error.

## 4. Proof on the Mac

- [ ] 4.1 Go through the section "Live app" of `docs/acceptance.md` with a test call. Spec: `live-app`, `live-suggestions`, `data-privacy`. Accept: the filled-in list is in the pull request description, and every failed item has an issue.
