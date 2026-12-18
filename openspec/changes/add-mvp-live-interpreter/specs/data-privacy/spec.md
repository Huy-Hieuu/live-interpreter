# data-privacy

## Purpose

Keeps what the user listens to and says under the user's control: session audio and text only travel between machines the user chose, audio is never stored, and the public repository never contains private data.

## ADDED Requirements

### Requirement: Processing only on user-controlled machines
Session audio and session text SHALL be sent only to the engine endpoints and the model servers that the user has configured.
The product SHALL NOT send session audio or text to any third-party service.

#### Scenario: Session with the default configuration
- **WHEN** a session runs with the default configuration
- **THEN** all network connections that carry session audio or text stay on the local machine

#### Scenario: Session with a GPU server
- **WHEN** a session runs with a GPU server endpoint configured
- **THEN** session audio and text are sent only to that endpoint and to no other remote address

### Requirement: No network access for models during a session
The product SHALL download models only during explicit setup or start-up steps, and SHALL be able to run a session with no internet access once the models are present.

#### Scenario: Offline session with the local engine
- **WHEN** the models are already present, the internet connection is off and the user runs a session with the local engine on a local audio file
- **THEN** captions and the transcript work as usual

### Requirement: Audio is never stored
Neither the client nor the engine SHALL write session audio to disk.
Audio SHALL be held only in memory, in buffers of limited size, and SHALL be discarded once it has been processed.

#### Scenario: Files after a session
- **WHEN** a session has finished
- **THEN** no audio file from that session exists on the client machine or on the engine machine

### Requirement: Engine keeps nothing after a stream
The engine SHALL NOT keep audio, transcript text or translation text of a stream after the stream has ended.

#### Scenario: Stream ended
- **WHEN** a stream ends
- **THEN** the engine holds no audio and no text of that stream, in memory or on disk

### Requirement: Logs and metrics without session content
By default, logs, statistics and saved metrics of the client and the engine SHALL NOT contain session audio, transcript text or translation text.
Logging of session text SHALL be possible only through an explicit debug option that is off by default.

#### Scenario: Default logging
- **WHEN** a session runs with default settings
- **THEN** the log files of the client and the engine contain no words from the session

#### Scenario: Debug option switched on
- **WHEN** the user switches on the debug option that logs text
- **THEN** the client or the engine prints a warning at start-up that session text will be logged

### Requirement: No usage tracking
The product SHALL NOT collect or send usage data, analytics or crash reports to anyone.

#### Scenario: Application in use
- **WHEN** the application is installed, started and used for sessions
- **THEN** it makes no connection for analytics, usage reporting or crash reporting

### Requirement: Local-only engine by default
The engine SHALL listen only on the local loopback address unless the user explicitly configures another address.

#### Scenario: Default engine start
- **WHEN** the engine is started without a configured listen address
- **THEN** it accepts connections only from the same machine

### Requirement: Repository free of private data
The repository SHALL NOT contain recordings or transcripts of real sessions, or names of people or organisations taken from them.
An automated check SHALL fail when an audio file or a transcript data directory is added to the repository.

#### Scenario: Audio file added by mistake
- **WHEN** a contributor adds an audio file to a commit
- **THEN** the automated check fails and names the file

### Requirement: Public test data only
Tests and evaluations SHALL use only publicly available audio and text with a licence that permits this use.
Test audio SHALL be downloaded on demand from its public source, verified against a recorded checksum, and kept outside version control.

#### Scenario: Evaluation data is fetched
- **WHEN** a contributor runs the evaluation for the first time
- **THEN** the public sample audio is downloaded, its checksum is verified, and the files are stored in a directory that version control ignores
