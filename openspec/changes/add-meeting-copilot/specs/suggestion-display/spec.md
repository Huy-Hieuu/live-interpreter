# suggestion-display

## Purpose

Shows help so calmly that it can be used while listening and speaking, and gives the user control over it.
How the live app shows its list of suggestions is specified by the change `add-live-app`.

## ADDED Requirements

### Requirement: One stable suggestion
At most one suggestion SHALL be current at any time.
Its English text SHALL appear complete and SHALL NOT change while it is current.

#### Scenario: A second question follows
- **WHEN** the other side asks a new question while a suggestion is visible and the user is not speaking
- **THEN** the old suggestion leaves before a new one appears

### Requirement: Suggestions leave by themselves
A suggestion SHALL stay while the user is saying it.
It SHALL leave within 2 seconds after the user has answered or after the other side has moved on to something else, and at the latest 30 seconds after it appeared.

#### Scenario: User reads it aloud
- **WHEN** the user says the suggested words over six seconds
- **THEN** the suggestion stays for those six seconds and leaves within 2 seconds after the user stops

#### Scenario: Short acknowledgement
- **WHEN** the user only says "mm-hm" or "okay" while thinking
- **THEN** the suggestion stays

#### Scenario: Topic has moved on
- **WHEN** the other side continues with a different topic without waiting for an answer
- **THEN** the suggestion leaves

### Requirement: Help on request
"Help me now" SHALL give a suggestion for the current moment even when the copilot would stay silent on its own.
Pressing it again while its suggestion is visible SHALL offer another way to respond: shorter, asking back, or declining politely.

#### Scenario: Help during silence
- **WHEN** the user asks for help after a statement that needed no reply
- **THEN** a suggestion that fits the last turns is shown

#### Scenario: Another way to respond
- **WHEN** the user asks for help again while the suggestion is visible
- **THEN** it is replaced once by the next alternative

### Requirement: Visible copilot state
When a copilot session starts, the client SHALL say that the copilot is on and whether text stays on this Mac or which provider receives it.
During the session it SHALL say when the state of the microphone changes.

#### Scenario: Cloud model in use
- **WHEN** a session starts with a cloud model
- **THEN** the name of the provider is printed before anything is sent
