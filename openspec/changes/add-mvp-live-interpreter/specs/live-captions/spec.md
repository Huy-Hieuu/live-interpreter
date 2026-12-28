# live-captions

## Purpose

Shows the user what is being said, translated into Vietnamese, in the terminal while a meeting, video or livestream plays, and gives the user control over starting and stopping a session.
The app for live calls is specified by the change `add-live-app`.

## ADDED Requirements

### Requirement: Translated captions
The client SHALL print the English text of each final segment and its Vietnamese translation as soon as each is available, with the audio source of the segment.

#### Scenario: Translation arrives
- **WHEN** the translation of a segment arrives
- **THEN** it is printed on a line of its own that names the segment

### Requirement: Fallback when a translation is missing
When the translation of a segment fails, the client SHALL say so, and the English original of that segment SHALL stay readable.

#### Scenario: Translation failed
- **WHEN** a translation event with a failure reason arrives for a segment
- **THEN** a line marks the segment as not translated and gives the reason

### Requirement: Session start and stop controls
The user SHALL be able to start and stop a session from the command line.
When starting, the user SHALL be able to choose the playback source (all system audio or one application) and whether the microphone is included.
Stopping a session SHALL finalise its transcript.

#### Scenario: Stop from the terminal
- **WHEN** the user interrupts a running session
- **THEN** capture stops, the transcript is finalised and its location is printed

### Requirement: Status display
The client SHALL say each change of the state of interpretation during a session: live, reconnecting, running on a fallback engine, or stopped by an error.
The status SHALL include the name of the engine endpoint in use.

#### Scenario: Engine connection lost
- **WHEN** the connection to the engine is lost during a session
- **THEN** the status changes to reconnecting within 10 seconds, and to live with the fallback endpoint's name once captions resume
