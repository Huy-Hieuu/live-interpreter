# Proposal: live app for client calls

## Why

A Vietnamese speaker in a call with an English-speaking client needs three things in one place: what the client said, what it means, and words to answer with.
The caption window and the suggestion panel gave these in two windows that had to be started and configured from the terminal.
They stayed silent too often, and nothing told the user when the sound of the client was lost.

## What Changes

- Add a live app with one window, opened with `li app [NOTES]`: choose the notes, start, pause, stop, and read the transcript afterwards.
- Show the client's words with their Vietnamese meaning while the client speaks.
- Offer words to say for everything the client says, with the newest in a place of its own and the older ones at their message.
- Prepare the answer before the client stops speaking.
- Turn a Vietnamese sentence into one to say in English.
- Notice when the sound of the client is lost, connect it again, and help from the microphone until it is back.
- Show and save the client's words once when loudspeakers bring them into the microphone too.
- Ask for the agreement of the user before text of a call is sent to a provider.
- **BREAKING**: remove the caption window, the suggestion panel, the menu bar item, their hotkeys, and the settings sections `[captions]` and `[hotkeys]`.
  `li start` always prints in the terminal, so its option for running without a window is gone, and so is the measurement of caption latency in that window.

### Scenarios of earlier changes

These scenarios described only the removed windows, and were removed from the two open changes:

- `add-mvp-live-interpreter`, `live-captions`: every scenario about full screen, focus, visible lines, original text, partial text, default sources, position, the menu, and latency up to the window.
- `add-mvp-live-interpreter`, `session-history`: "Open the last session from the menu".
- `add-meeting-copilot`, `suggestion-display`: "Gist arrives later", "Suggestion appears while the user types", "Typing Vietnamese", "Hotkey in another application", "Hotkey already taken", "Question missed" and "Longest suggestion on a small screen".

These were changed to describe the terminal: "Translation arrives", "Translation failed", stopping a session, "Engine connection lost" and "Cloud model in use".

## Out of scope

- Speaking for the user, or sending sound into the call.
- Languages other than English to Vietnamese.
- Macs older than macOS 26, and other systems; the terminal commands stay for them.
- Speech recognition on a GPU server for the live app; `li start` keeps it.
- Changing the hotkeys of the live app.
- Telling several people on the client's side apart.
- Signed and packaged downloads; the app is built on the Mac of the user.

## Capabilities

### New Capabilities

- `live-app`: the window, the course of a call, the client's words, lost sound, echo, agreement, and the end of a call.
- `live-suggestions`: what the app offers to say, when, and on request.

### Modified Capabilities

- `data-privacy`: the live app may send text, never sound, to the providers the user agreed to.

## Impact

- **Code**: a small native app, a Python part that it starts, and one page; the package of the old windows and its tests are deleted.
- **Dependencies**: the window library of the old windows is removed; the app uses only what macOS brings.
- **Configuration**: a new section `[live]`; a file that still has `[captions]` or `[hotkeys]` is refused with a message that names the section.
- **Permissions**: the app has its own permissions for the microphone and for screen and system audio recording.
