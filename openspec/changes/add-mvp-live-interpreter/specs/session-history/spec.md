# session-history

## Purpose

Lets the user find and manage the transcripts of past sessions: see what exists, open one, give it a better title, or delete it.

## ADDED Requirements

### Requirement: List of past sessions
The client SHALL list all saved sessions, newest first, with title, start date and time, duration and number of segments.

#### Scenario: Several sessions saved
- **WHEN** the user asks for the list of sessions and three sessions are saved
- **THEN** the three sessions are listed, newest first, each with title, start time, duration and number of segments

#### Scenario: No sessions yet
- **WHEN** the user asks for the list of sessions and none is saved
- **THEN** the client says that there are no sessions yet and does not report an error

### Requirement: Open a past session
The user SHALL be able to open the transcript of any listed session, either as text in the terminal or as its Markdown file in the default application.

#### Scenario: Open by identifier
- **WHEN** the user opens a session by its identifier
- **THEN** its transcript is shown with original text and translation

#### Scenario: Unknown identifier
- **WHEN** the user opens a session with an identifier that does not exist
- **THEN** the client reports that the session was not found and changes nothing

### Requirement: Recent sessions in the application menu
The application's menu SHALL offer the most recent sessions, and choosing one SHALL open its Markdown transcript.

#### Scenario: Open the last session from the menu
- **WHEN** the user chooses the most recent session from the application's menu
- **THEN** its Markdown transcript opens in the default application

### Requirement: Rename a session
The user SHALL be able to change the title of a saved session.
The new title SHALL appear in the list and in the regenerated exports.

#### Scenario: Title changed
- **WHEN** the user renames a session
- **THEN** the list shows the new title and the session's exports carry the new title

### Requirement: Delete a session
The user SHALL be able to delete a saved session after an explicit confirmation.
Deleting a session SHALL remove all data stored for it.

#### Scenario: Deletion confirmed
- **WHEN** the user deletes a session and confirms
- **THEN** the session no longer appears in the list and none of its files remain in the storage location

#### Scenario: Deletion not confirmed
- **WHEN** the user starts to delete a session and does not confirm
- **THEN** the session and all its files are unchanged

### Requirement: Recovered sessions are listed
Sessions that were recovered after a crash SHALL appear in the list like any other session and SHALL be marked as recovered.

#### Scenario: Session recovered after a crash
- **WHEN** a session was recovered after the application crashed
- **THEN** it appears in the list with a marker that it was recovered
