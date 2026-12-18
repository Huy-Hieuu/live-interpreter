# backend-selection

## Purpose

Lets the user choose by configuration where recognition and translation run, an engine on the Mac or an engine on a GPU server, and keeps captions and the transcript going when the preferred engine fails.

## ADDED Requirements

### Requirement: Local and GPU server engine profiles
The product SHALL provide an engine profile that runs on an Apple Silicon Mac and an engine profile that runs on an NVIDIA GPU server.
Switching between them SHALL require only a configuration change, with the same client and the same engine program.

#### Scenario: Switch from local to GPU server
- **WHEN** the user changes the configured engine endpoints from the local engine to a GPU server engine and starts a session
- **THEN** the session runs on the GPU server engine with no other change on the client

#### Scenario: Same engine program on both machines
- **WHEN** the engine is started with the local profile on a Mac and with the GPU server profile on a GPU server
- **THEN** both are started with the same command, differing only in the selected profile

### Requirement: Ordered engine endpoints
The configuration SHALL hold a list of engine endpoints in order of preference.
At the start of a session the client SHALL use the first endpoint that reports ready within 3 seconds.

#### Scenario: Preferred endpoint is ready
- **WHEN** the first configured endpoint reports ready within 3 seconds
- **THEN** the session uses that endpoint

#### Scenario: Preferred endpoint is unreachable
- **WHEN** the first configured endpoint does not answer within 3 seconds and the second one is ready
- **THEN** the session uses the second endpoint and the user is told which endpoint is in use

#### Scenario: Only one endpoint configured
- **WHEN** only a local endpoint is configured
- **THEN** the session uses the local engine and no connection to any other machine is attempted

### Requirement: Managed local engine
When a local endpoint is selected, the client SHALL start the local engine itself, wait until it is ready, and stop it when the application quits.
The user SHALL NOT need to start the local engine by hand.

#### Scenario: Local engine started on demand
- **WHEN** a session needs the local endpoint and no local engine is running
- **THEN** the client starts the local engine and opens its streams once the engine reports ready

#### Scenario: Local engine crashes
- **WHEN** the local engine exits unexpectedly during a session
- **THEN** the client restarts it and continues the session

### Requirement: Failover during a session
When the connection to the engine in use is lost, or the engine does not respond for 10 seconds, the client SHALL switch to the next configured endpoint and continue the same session and the same transcript.

#### Scenario: GPU server becomes unreachable
- **WHEN** the network connection to the GPU server engine drops during a session and a local endpoint is configured
- **THEN** the client continues the session on the local engine and tells the user that the fallback is in use

#### Scenario: Engine stops responding
- **WHEN** the engine in use sends nothing for 10 seconds while the connection stays open
- **THEN** the client treats the engine as failed and switches to the next endpoint

### Requirement: No speech lost on failover
On failover the client SHALL send again all audio after the last committed position reported by the failed engine, for up to 60 seconds of audio.
Speech in that range SHALL appear in the transcript exactly once.

#### Scenario: Engine killed in the middle of a sentence
- **WHEN** the engine in use is killed while a speaker is in the middle of a sentence and a second endpoint is available
- **THEN** the complete sentence appears in the transcript once, produced by the second engine

#### Scenario: Outage longer than the replay limit
- **WHEN** no engine is available for longer than 60 seconds
- **THEN** the audio older than the replay limit is dropped and a gap covering it is recorded in the transcript

### Requirement: Session survives the loss of all engines
When no configured endpoint is available, the client SHALL keep capturing audio, keep trying the endpoints, and keep the session and its transcript open.
The client SHALL tell the user that captions are interrupted.

#### Scenario: All endpoints down for a short time
- **WHEN** every endpoint is unavailable for 20 seconds and then one becomes ready
- **THEN** the audio of those 20 seconds is processed after reconnection and no gap is recorded

### Requirement: Stable engine choice within a session
After a failover, the client SHALL stay on the fallback endpoint for the rest of the session unless that endpoint fails too.
The next session SHALL start again from the first endpoint in the configured order.

#### Scenario: Preferred endpoint comes back
- **WHEN** the preferred endpoint becomes reachable again after a failover
- **THEN** the current session stays on the fallback endpoint and the next session uses the preferred endpoint

### Requirement: Visible engine in use
The client SHALL show which endpoint is in use and whether it is the preferred one or a fallback.
The transcript SHALL record which endpoint, profile and models produced each part of the session.

#### Scenario: Transcript after a failover
- **WHEN** a session used the GPU server engine for the first 20 minutes and the local engine afterwards
- **THEN** the saved transcript records both engines with the time at which each one started to be used
