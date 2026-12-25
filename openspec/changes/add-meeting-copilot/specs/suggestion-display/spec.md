# suggestion-display

## Purpose

Shows help so calmly that it can be used while listening and speaking, and gives the user control over it without leaving the meeting application.

## ADDED Requirements

### Requirement: One stable suggestion
At most one suggestion SHALL be visible at any time.
Its English text SHALL appear complete, and neither its text nor its position SHALL change while it is visible.
Showing or removing a suggestion SHALL NOT move the captions.

#### Scenario: Gist arrives later
- **WHEN** the Vietnamese gist becomes available after the English text is shown
- **THEN** it appears in space that was already reserved, and the English text does not move

#### Scenario: A second question follows
- **WHEN** the other side asks a new question while a suggestion is visible and the user is not speaking
- **THEN** the old suggestion leaves before a new one appears

### Requirement: Suggestions leave by themselves
A suggestion SHALL stay while the user is saying it.
It SHALL leave within 2 seconds after the user has answered, after the other side has moved on to something else, or after the user dismissed it, and at the latest 30 seconds after it appeared.

#### Scenario: User reads it aloud
- **WHEN** the user says the suggested words over six seconds
- **THEN** the suggestion stays for those six seconds and leaves within 2 seconds after the user stops

#### Scenario: Short acknowledgement
- **WHEN** the user only says "mm-hm" or "okay" while thinking
- **THEN** the suggestion stays

#### Scenario: Topic has moved on
- **WHEN** the other side continues with a different topic without waiting for an answer
- **THEN** the suggestion leaves

### Requirement: Focus stays in the meeting
The suggestion window SHALL stay above other windows, including full-screen applications, and SHALL NOT take keyboard focus.
Only "say this in English" SHALL accept typing, only after the user asked for it, and focus SHALL return to the meeting application when the input is sent or cancelled.

#### Scenario: Suggestion appears while the user types
- **WHEN** a suggestion appears while the user types in the chat of a full-screen meeting application
- **THEN** every key goes to the chat

#### Scenario: Typing Vietnamese
- **WHEN** the user presses the hotkey for "say this in English", types with a Vietnamese input method and presses Enter
- **THEN** the English words are shown, and the next key goes to the meeting application

### Requirement: Global hotkeys
While a copilot session runs, the user SHALL be able to ask for help now, open "say this in English", see what was just asked, and dismiss the suggestion with system-wide hotkeys.
The hotkeys SHALL be configurable, and a hotkey that cannot be used SHALL be reported when the session starts.

#### Scenario: Hotkey in another application
- **WHEN** a meeting application is in front and the user presses the hotkey for help
- **THEN** help is shown and the meeting application stays in front

#### Scenario: Hotkey already taken
- **WHEN** a configured hotkey cannot be registered
- **THEN** the user sees which one, and the other hotkeys work

### Requirement: Help on request
"Help me now" SHALL give a suggestion for the current moment even when the copilot would stay silent on its own.
Pressing it again while its suggestion is visible SHALL offer another way to respond: shorter, asking back, or declining politely.

#### Scenario: Help during silence
- **WHEN** the user presses the hotkey after a statement that needed no reply
- **THEN** a suggestion that fits the last turns is shown

#### Scenario: Another way to respond
- **WHEN** the user presses the hotkey again while the suggestion is visible
- **THEN** it is replaced once by the next alternative

### Requirement: What was just asked
"What did they just ask" SHALL show the last question or request of the other side in English and Vietnamese within 0.5 seconds, using text that is already available.

#### Scenario: Question missed
- **WHEN** the user presses the hotkey after missing a question
- **THEN** the English question and its Vietnamese translation are shown within 0.5 seconds

### Requirement: Readable in every setting
The suggestion SHALL be readable above light and dark backgrounds with a text contrast of at least 7 to 1, at every font size the captions offer, and SHALL fit on a screen of 1280 by 800 points without cutting text.

#### Scenario: Longest suggestion on a small screen
- **WHEN** a suggestion of 30 words with its gist and reason is shown on a screen of 1280 by 800 points
- **THEN** all its text is visible and does not cover the captions

### Requirement: Visible copilot state
While a copilot session runs, the window SHALL show that the copilot is on, whether text stays on this Mac or which provider receives it, and the state of the microphone.

#### Scenario: Cloud model in use
- **WHEN** a session runs with a cloud model
- **THEN** the name of the provider is visible during the whole session
