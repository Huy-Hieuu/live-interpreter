# interpretation-stream

## ADDED Requirements

### Requirement: Speech activity events
The engine SHALL tell the client when speech in the stream pauses and when it resumes, with the position on the session timeline.
Before it reports a pause, it SHALL have sent the text recognised up to that pause.
On the reference hardware the pause SHALL be reported within 0.6 seconds (median) of the end of speech.

#### Scenario: Speaker stops
- **WHEN** a speaker finishes a sentence and stops
- **THEN** the client receives the complete text of the sentence and then the pause event

#### Scenario: Speaker continues after a short pause
- **WHEN** a speaker pauses for 300 milliseconds and continues
- **THEN** the client receives a pause event and then a resume event, and the open segment is not closed because of that pause

### Requirement: Activity events are optional for clients
Speech activity events SHALL be an addition to protocol version 1.
A client that does not know them SHALL work as before, and a client SHALL work with an engine that does not send them.

#### Scenario: Older engine
- **WHEN** a client with the copilot switched on is connected to an engine that sends no activity events
- **THEN** turns are detected from final segments, and suggestions still appear, later
