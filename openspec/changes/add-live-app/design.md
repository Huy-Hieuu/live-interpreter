# Design: live app for client calls

Motivation and scope are in `proposal.md`; the required behaviour is in `specs/`.

## Overview

```mermaid
flowchart LR
    capture["Native app<br/>capture, recognition, window"] -->|words, one JSON object per line| brain["Python brain<br/>meaning, suggestions, transcript"]
    brain -->|events for the page| capture
    capture --> page["One page"]
    brain -->|text only| models["Models"]
```

The native app owns everything that needs macOS: permissions, sound, recognition, window and hotkeys.
The Python part owns everything that needs judgement, and reuses the coach, the notes, the models and the transcript of the terminal commands.

## Decisions

### D1. A native app, a Python brain and one page

- **Decision**: a small Swift app starts `li brain` and shows one HTML page.
- **Why**: permissions belong to an app with a stable identity, and the logic of the copilot exists and is tested in Python.
- **Alternatives**: keep the Qt windows (two windows, a large dependency, permissions tied to the terminal); write everything in Swift (the coach, the checks and the scoring would exist twice); a page in a browser (cannot capture system sound or stay above a full-screen call).

### D2. Recognition on the Mac by macOS

- **Decision**: the live app uses the speech recognition that macOS brings.
- **Why**: words arrive while they are spoken, there is no model to load, and sound stays on the Mac.
- **Alternatives**: the engine of `li start` (needs memory for its models beside a call, and gives text in steps); a cloud recogniser (sound would leave the Mac).
- **Steps**: the recognition gives its words about once a second, counted from its start, so the last word of a question can wait for almost a second.
  A second recognition of the client runs half a step apart, and its newest words are added to those of the first.
  Only the first one makes lines and the transcript.
- **Alternatives for the steps**: end the recognition at each pause (it invented words and lost a question); a third recognition (saves less than 0.1 s more on average).
- **Cost**: macOS 26 is needed.
  The engine stays for the terminal and for older systems.

### D3. Always offer words

- **Decision**: every turn of the client gets a suggestion; the newest has a place of its own and the older ones stay at the message that they were for (see `redesign-call-screen`).
- **Why**: a user who is lost cannot judge which moment needed help, and an answer that came late is still useful to read.
- **Alternatives**: stay silent unless a question is recognised (the rule of the terminal copilot; it missed moments); hide old suggestions (the user looks for them again).

### D4. Prepare the answer before the client stops

- **Decision**: a question is recognised by its beginning, the request starts then, and the answer is checked against the whole turn when it ends.
  The model is told that the last words may be missing, and answers the question that the words point to.
  Words that do not yet say which question it is are not sent.
- **Why**: the pause after a question is the only time to read.
- **Alternatives**: ask only when the turn is over (the answer comes late); show the early answer unchecked (it can answer a question that turned around).

### D5. Lost sound is noticed by comparing both sides

- **Decision**: a silent Mac is normal, so the app looks for a voice in the microphone while the Mac is silent.
  It builds the capture again first, then tells the user and takes the client's words from the microphone.
- **Alternatives**: warn after a fixed silence (false alarms while the user speaks); do nothing (the user finds out after the call).

### D6. The end of a call follows the pipe

- **Decision**: the brain ends when its input closes, and the app waits at most 4 seconds before it ends the brain by force.
- **Why**: a process that belongs to nobody would keep a call open; a closed pipe also covers a crash of the app.
- **Alternatives**: a server with a port (needs a token and can be left behind); a signal alone (a crashed app sends none).

### D7. One user interface

- **Decision**: delete the old windows in the same change, with their settings.
- **Alternatives**: keep both (two places for every fix, and a user who does not know which one to open); ignore the old settings silently (the user would think that they still work).

## Risks

- The app is signed for this Mac only, so a new build can lose its permissions.
  It is therefore built again only when its source changed; the Python part and the page stay outside the bundle.
- The screen can show words for a moment that is over.
  They are therefore much weaker than new words, and older ones wait at their message.

## Later, if needed

| Option | Trigger |
| --- | --- |
| Hotkeys that can be changed | A hotkey collides with a call application. |
| A signed download | People who do not have the developer tools want to use it. |
| Another language pair | A user who needs it. |
| Telling several clients apart | Calls in which the question is often for somebody else. |
