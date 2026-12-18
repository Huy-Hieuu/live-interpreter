# session-transcript

## Purpose

Keeps a complete written record of each session, whether it was a meeting, a video or a livestream, with the English original and the Vietnamese translation side by side, so the user can use it as reference material afterwards.

## ADDED Requirements

### Requirement: One transcript per session
The client SHALL create one transcript for every session, from the moment the session starts until it is stopped.
A transcript SHALL record a unique session identifier, a title, the start and end time, the source and target language, the audio sources that were captured, and the engines that were used.

#### Scenario: Session started and stopped
- **WHEN** the user starts a session and stops it 30 minutes later
- **THEN** one transcript exists for that session with its start time, end time and a duration of 30 minutes

#### Scenario: Session without a title
- **WHEN** the user starts a session without giving a title
- **THEN** the transcript gets a default title built from its start date and time

### Requirement: Segment records
A transcript SHALL contain every final segment of the session with its identifier, audio source, start time, end time, English original and Vietnamese translation.
A segment whose translation failed SHALL be kept with its original text and marked as not translated.

#### Scenario: Translated segment
- **WHEN** a final segment and its translation have been received
- **THEN** the transcript contains one record with both texts and the segment's time range

#### Scenario: Segment without translation
- **WHEN** the translation of a segment failed
- **THEN** the transcript contains the segment with its original text and a marker that the translation is missing

### Requirement: Audio source of each segment
Every segment SHALL be attributed to the audio source it was captured from: `system`, `app` or `mic`.
Segments from the `mic` source SHALL be presented as the user's own speech.

#### Scenario: Meeting with the microphone on
- **WHEN** another participant speaks and then the user answers into the microphone
- **THEN** the transcript contains a segment of the playback source followed by a `mic` segment

#### Scenario: Video without the microphone
- **WHEN** the user runs a session on a video with the microphone off
- **THEN** every segment of the transcript is attributed to the playback source

### Requirement: Chronological order across sources
Exports of a transcript SHALL list segments of all sources in a single sequence ordered by start time.

#### Scenario: Interleaved sources
- **WHEN** segments of the playback source and of the `mic` source alternate during a session
- **THEN** the exported transcript lists them in the order in which they were spoken

### Requirement: Incremental and crash-safe saving
The client SHALL save every final segment and every translation to durable storage within 1 second of receiving it.
After a crash, a forced quit or a power loss, everything saved up to that point SHALL be recoverable.

#### Scenario: Application killed during a session
- **WHEN** the application is killed 40 minutes into a session
- **THEN** after the next start the transcript of those 40 minutes is available, except for at most the last second

#### Scenario: Unfinished session is completed
- **WHEN** the application starts and finds a session that was never stopped
- **THEN** it finalises that session's transcript, marks it as recovered and produces its exports

### Requirement: Empty sessions are not kept
A session that ends without any final segment SHALL NOT be kept in storage.

#### Scenario: Session stopped before any speech
- **WHEN** the user starts a session and stops it before any speech was recognised
- **THEN** no transcript is saved and the session does not appear in the history

### Requirement: Markdown export
When a session is stopped, the client SHALL write a Markdown file that a person can read without any tool.
The file SHALL contain the session title, date, duration and languages, followed by all segments, each with its time, its audio source, the English original and the Vietnamese translation.

#### Scenario: Readable transcript
- **WHEN** the user opens the Markdown file of a finished session
- **THEN** each segment shows the time since the start of the session, the audio source, the original text and the translation

### Requirement: JSON export
When a session is stopped, the client SHALL write a JSON file that contains the same information as the Markdown file in a documented, versioned structure with times in milliseconds.

#### Scenario: Machine-readable transcript
- **WHEN** a program reads the JSON file of a finished session
- **THEN** it finds a schema version, the session details and a list of segments with identifier, audio source, start time, end time, original text and translation

#### Scenario: Both exports agree
- **WHEN** the Markdown file and the JSON file of the same session are compared
- **THEN** they contain the same segments in the same order

### Requirement: Gaps are recorded
The transcript SHALL record every time range in which audio was lost or not processed, with its audio source and a reason.
Exports SHALL show these gaps at their position in the sequence.

#### Scenario: Audio lost during a session
- **WHEN** 15 seconds of audio are lost during a session
- **THEN** both exports show a gap of 15 seconds at that position with the reason

### Requirement: Exports can be regenerated
The user SHALL be able to regenerate the Markdown and JSON files of any saved session from its saved data.

#### Scenario: Regenerate after a title change
- **WHEN** the user renames a session and regenerates its exports
- **THEN** both files show the new title and the same segments as before

### Requirement: Storage location
Transcripts SHALL be stored in a per-user data directory, in one directory per session.
The location SHALL be configurable, and the default location SHALL be outside any source code repository.

#### Scenario: Default location
- **WHEN** the user has not configured a location and finishes a session
- **THEN** the transcript is stored under the application's per-user data directory

#### Scenario: Custom location
- **WHEN** the user configures another directory
- **THEN** new sessions are stored there
