# Proposal: a call screen that can be read along

## Why

During a call the user reads the window in looks of a second or two, while he listens and speaks.
The screen of the live app made him search in each of these looks.
The newest words of the client grew at the lower edge, the words to say stood at the top in a block that changed its height, and his own words were one small grey line.
Only two or three sentences of the client were in view, so one look away lost the thread of the call.

## What Changes

- Show the call as one conversation: the client on the left, his own words on the right, the newest at the lower edge, and at least five messages in view at the default size of the window.
- Join what one speaker says in a row into messages that end where sentences end, and put both sides in the order in which their words began.
- Give the words to say one place of one size next to the newest words of the conversation.
- Lead with Vietnamese where he must understand, and with English where he must speak.
- Say which message of the client the words to say answer.
- Keep earlier and late suggestions behind a mark at their message, where they do not compete with the words to say.
- Keep still what he reads: new words, late meanings and new suggestions do not resize text, and do not move it while the newest message has room.
- Keep his place when he scrolls back, with one button back to the newest words.
- Make a paused call, lost sound, late words, waiting and the beginning of a call plain, and make the controls quiet.
- Add an invented call that plays through the page, so that the screen can be looked at and measured without a call.
- Tell the page when the words of a line began, and whether a meaning is settled.

### Requirements of an earlier change

The screen is described by `add-live-app`, which is still open, so three sentences of its requirements were changed in place:

- `live-app`, "The client's words with their meaning": the English of a sentence is in view while its message is the newest, and on request afterwards.
- `live-suggestions`, "Words for every turn": the newest suggestion has a place of its own; it is no longer "on top".
- `live-suggestions`, "Earlier suggestions stay in a list" is now "Earlier suggestions stay with their message".

## Out of scope

- Recognition, the quality of the translation, the prompts, the timing of suggestions, and the models.
- The screens before and after a call, and the recap.
- The native part of the app: the window, its default size and the hotkeys.
- More than the newest 80 messages on the screen; the transcript keeps the whole call.
- A test in continuous integration that runs the page in a browser.

## Capabilities

### New Capabilities

- `call-screen`: what the user sees during a call, where each part stands, and what may move.

### Modified Capabilities

None.
The capabilities `live-app` and `live-suggestions` are not archived yet; their text was changed in `add-live-app`, as listed above.

## Impact

- **Code**: the page of the live app (markup, styles, script), and two fields more in what the brain tells the page; the native app is unchanged and needs no new build.
- **New file**: `demo.js` beside the page, loaded only when the page is opened with `?demo`.
- **Documents**: the guide for the user, the acceptance list with a new section "Call screen", and a traceability file for this change.
- **Dependencies**: none.
