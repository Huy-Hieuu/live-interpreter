# meeting-context

## Purpose

Gives the copilot what a well-prepared colleague would know: the user's notes for this person or project, the right spelling of names and terms, and what has been said so far in the call.

## ADDED Requirements

### Requirement: Notes prepared before the call
The user SHALL be able to keep one folder of notes per person or project and choose one for a session.
Markdown, plain text, PDF and Word files SHALL be read when the session starts.
A session without notes SHALL work.

#### Scenario: Folder chosen
- **WHEN** the user starts a session with the notes of a project
- **THEN** suggestions can use the facts in that folder and in no other folder

#### Scenario: Unreadable file
- **WHEN** a file in the folder cannot be read or contains no text
- **THEN** the user is told which file is left out, and the session starts with the others

### Requirement: No silent loss of notes
When the notes are longer than what the copilot can use, the user SHALL be told before the call which files are used only in part or not at all.

#### Scenario: Too many notes
- **WHEN** the user checks a folder that is longer than the limit
- **THEN** the check names the limit, the size, and the files that do not fit

### Requirement: Notes stay outside the repository
Notes, transcripts, suggestions and recaps SHALL be stored only in the user's application data directory.

#### Scenario: Session in a source checkout
- **WHEN** the user runs a copilot session from a checkout of the repository
- **THEN** no file is created or changed inside the checkout

### Requirement: Names and terms
The copilot SHALL recognise names and terms of the notes when speech recognition misspells them, and SHALL use the right spelling in suggestions, in "what did they just ask" and in the recap.
The user SHALL be able to add terms and known mishearings.
The transcript SHALL keep the recognised text.

#### Scenario: Misheard product name
- **WHEN** the notes contain the term "Kafka" and the recognised text says "cough car"
- **THEN** the suggestion talks about Kafka

#### Scenario: Ordinary word that resembles a term
- **WHEN** an ordinary sentence contains a word that only resembles a term
- **THEN** the word is not replaced

### Requirement: Memory of the call
During a session the copilot SHALL remember what both sides said, the open questions, the numbers mentioned and the promises made, and SHALL use them in suggestions.
The memory SHALL have a limited size, so that a session of three hours does not become slower.

#### Scenario: Number from earlier in the call
- **WHEN** the other side named a start date 40 minutes ago and now asks whether the start still works
- **THEN** the suggestion can refer to that date

#### Scenario: Question already answered
- **WHEN** the user has already answered a question and the other side only repeats the answer
- **THEN** no suggestion for that question is shown

### Requirement: Both sides are told apart
The copilot SHALL treat microphone speech as the user's and playback speech as the other side's.
Speech of the other side that reaches the microphone through loudspeakers SHALL NOT count as speech of the user.

#### Scenario: Loudspeakers instead of headphones
- **WHEN** the other side asks a question over loudspeakers and the microphone picks it up
- **THEN** the copilot does not treat the question as asked or answered by the user, and shows its suggestion

#### Scenario: User repeats words of the other side
- **WHEN** the user answers with a few words the other side has just used
- **THEN** the answer counts as speech of the user
