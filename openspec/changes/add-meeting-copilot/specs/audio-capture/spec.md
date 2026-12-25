# audio-capture

## MODIFIED Requirements

### Requirement: Optional microphone capture
The client SHALL capture the user's microphone as the source `mic` when microphone capture is switched on for the session.
Microphone capture SHALL be off by default, and while it is off the client SHALL NOT open the microphone or ask for microphone permission.
Switching the copilot on SHALL switch microphone capture on for its sessions, and the client SHALL say so.

#### Scenario: Microphone switched on
- **WHEN** microphone capture is switched on and the user speaks
- **THEN** the client receives that speech on the `mic` source

#### Scenario: Microphone off by default
- **WHEN** a session starts with default settings
- **THEN** no `mic` stream is produced and no microphone permission prompt appears

#### Scenario: Copilot session
- **WHEN** the user starts a session with the copilot switched on
- **THEN** the microphone is captured, and the client shows that it is

## ADDED Requirements

### Requirement: Microphone health
While the microphone is part of a session, the client SHALL show whether the user's speech has been recognised yet, and until then its input level.
A problem of the microphone SHALL NOT end the session or the captions of the other side.
Within 5 seconds it SHALL warn when the microphone delivers no data, only digital silence, or a level at which speech cannot be recognised.

#### Scenario: Microphone delivers silence
- **WHEN** the microphone delivers only digital silence for 5 seconds
- **THEN** a warning says that the microphone gives no sound and what to check

#### Scenario: Microphone stops during the call
- **WHEN** the microphone stops delivering data in the middle of a session
- **THEN** the warning appears within 5 seconds, and playback capture continues

#### Scenario: User has not been heard yet
- **WHEN** the other side has spoken for one minute and no speech of the user has been recognised
- **THEN** the client says that it has not heard the user yet

#### Scenario: Microphone works
- **WHEN** the user says a first sentence
- **THEN** the client shows that it heard the user

### Requirement: Microphone follows the input device
When the default input device changes during a session, the client SHALL continue with the new device within 3 seconds and SHALL record the lost time as a gap on the `mic` source.

#### Scenario: Headset connected during the call
- **WHEN** the user connects a headset that becomes the default input device
- **THEN** speech into the headset is recognised within 3 seconds and the session continues
