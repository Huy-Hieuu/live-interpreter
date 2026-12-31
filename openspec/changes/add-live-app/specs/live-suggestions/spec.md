# live-suggestions

## Purpose

Makes sure that the user of the live app always has words to say, early enough to use them.

## ADDED Requirements

### Requirement: Words for every turn
While the live app listens, it SHALL offer words for every turn of the client that is more than an acknowledgement, not only for questions.
The newest suggestion SHALL have a place of its own, with its Vietnamese meaning.

#### Scenario: Client tells a story
- **WHEN** the client tells something without asking a question
- **THEN** a suggestion that keeps the conversation going is shown

#### Scenario: Remark after an open question
- **WHEN** an answer to a question is shown and the client adds a remark
- **THEN** the answer keeps its place

#### Scenario: Question right after the user's own answer
- **WHEN** the client asks the next question before the end of the user's own answer has been recognised
- **THEN** words for that question are shown

### Requirement: Earlier suggestions stay with their message
Earlier suggestions SHALL stay readable at the message of the client that they were for, as long as that message is on the screen.
A suggestion that became ready after its moment SHALL go there too and SHALL NOT take the place of the newest one.

#### Scenario: Answer comes too late
- **WHEN** a suggestion is ready only after somebody went on speaking
- **THEN** it appears at the question it answers, and the place of the newest suggestion is not changed

### Requirement: Answer ready before the client stops
The app SHALL begin to prepare an answer as soon as a question can be recognised, before the client has finished.
An answer that was prepared early SHALL be checked against the whole turn, and SHALL be replaced when the turn needs a different one.

#### Scenario: Question is recognised early
- **WHEN** an answer was prepared while the client still finished a question
- **THEN** it is shown when the client stops

#### Scenario: Last words change the question
- **WHEN** the last words of the client turn the question around
- **THEN** the early answer is not shown

#### Scenario: Whole question needs another answer
- **WHEN** the check against the whole turn finds that the early answer does not fit
- **THEN** the answer to the whole question takes its place

### Requirement: Help on request in the app
The user SHALL be able to ask for a suggestion, or for another way to say it, with a button and with a hotkey that works while another application is in front.

#### Scenario: Another way to say it
- **WHEN** the user asks again while a suggestion is shown
- **THEN** a different way to respond is shown

#### Scenario: Hotkey in the call application
- **WHEN** the user presses the hotkey while the call application is in front
- **THEN** a suggestion appears and the call application stays in front

### Requirement: Own words in English
The user SHALL be able to type a sentence in Vietnamese and get it in simple spoken English, with every figure kept.

#### Scenario: User types a Vietnamese sentence
- **WHEN** the user enters a Vietnamese sentence with a figure
- **THEN** an English sentence with the same meaning and the same figure is shown
