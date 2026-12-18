# audio-capture

## Purpose

Captures the audio that is playing on the user's Mac, from a meeting, a video, a livestream or anything else, and optionally the microphone, and delivers it as labelled audio streams that the rest of the product can interpret.

## ADDED Requirements

### Requirement: System audio capture without a virtual driver
The client SHALL capture all audio that the Mac is playing, without requiring the user to install a virtual audio device or to change the selected output device.
The captured stream SHALL be labelled with the source `system`.

#### Scenario: Any playing audio is captured
- **WHEN** a session is running and any application plays speech
- **THEN** the client receives that speech on the `system` source

#### Scenario: The user keeps hearing the audio
- **WHEN** capture starts or stops
- **THEN** the user keeps hearing the audio through the same output device and at the same volume as before

### Requirement: Independence from the playing application
The client SHALL capture audio the same way for every application, including meeting applications, browsers and video players, without a plugin, a browser extension or a bot that joins a call.

#### Scenario: Video in a browser tab
- **WHEN** a video or a meeting plays in a browser tab
- **THEN** its audio is captured with no browser extension installed

#### Scenario: Desktop meeting application
- **WHEN** a meeting runs in a desktop meeting application
- **THEN** the audio of the other participants is captured with no plugin installed in that application

### Requirement: Application audio capture
The user SHALL be able to limit capture to the audio of one chosen application instead of all system audio.
The captured stream SHALL be labelled with the source `app`, and sounds of other applications SHALL NOT be part of it.

#### Scenario: Only the chosen application is captured
- **WHEN** capture is limited to a browser and another application plays a notification sound
- **THEN** the `app` stream contains the browser's audio and not the notification sound

#### Scenario: Chosen application is not running
- **WHEN** the user starts a session limited to an application that is not running
- **THEN** the client reports that the application was not found and does not start a session that would capture nothing

### Requirement: Optional microphone capture
The client SHALL capture the user's microphone as the source `mic` when microphone capture is switched on for the session.
Microphone capture SHALL be off by default, and while it is off the client SHALL NOT open the microphone or ask for microphone permission.

#### Scenario: Microphone switched on
- **WHEN** microphone capture is switched on and the user speaks
- **THEN** the client receives that speech on the `mic` source

#### Scenario: Microphone off by default
- **WHEN** a session starts with default settings
- **THEN** no `mic` stream is produced and no microphone permission prompt appears

### Requirement: Uniform audio format and timeline
Every captured stream SHALL be delivered as 16 kHz, mono, 16-bit PCM, whatever the format of the underlying device.
Every stream SHALL carry its position on a single session timeline that starts at zero when the session starts, so that streams from different sources can be ordered against each other.

#### Scenario: Device uses another sample rate
- **WHEN** the output device runs at 48 kHz stereo
- **THEN** the `system` stream is delivered as 16 kHz mono 16-bit PCM

#### Scenario: Two sources on one timeline
- **WHEN** the user speaks into the microphone two seconds after speech starts on the `system` source
- **THEN** the positions of the two streams differ by two seconds, within 200 ms

### Requirement: Clear handling of missing permissions
The client SHALL detect that a required audio permission is missing and SHALL tell the user which permission is missing and where to grant it.
The client SHALL NOT run a session that silently produces an empty transcript because of a missing permission.

#### Scenario: System audio permission denied
- **WHEN** the user starts a session and the system audio permission has not been granted
- **THEN** the client shows a message that names the permission and the system settings location, and does not report the session as live

#### Scenario: Stream delivers only silence
- **WHEN** a capture stream has delivered only digital silence for the first 30 seconds of a session
- **THEN** the client shows a non-blocking warning that no audio is being received from that source

### Requirement: Recovery from capture interruptions
The client SHALL resume capture automatically within 3 seconds after the audio device changes or the capture mechanism stops unexpectedly.
The client SHALL record the interrupted time range as a gap on the affected source.

#### Scenario: Headphones connected during a session
- **WHEN** the user connects headphones and the system output device changes
- **THEN** capture resumes within 3 seconds and the session continues

#### Scenario: Capture mechanism crashes
- **WHEN** the capture mechanism exits unexpectedly during a session
- **THEN** the client restarts it, capture resumes, and a gap covering the lost time range is recorded

### Requirement: Audio file input for testing
The client SHALL accept an audio file in place of live capture, and SHALL feed it through the same path as live audio, either at real-time pace or as fast as possible.

#### Scenario: File replay at real-time pace
- **WHEN** the user runs a session from a 60 second audio file at real-time pace
- **THEN** the audio is delivered over 60 seconds, within 1 second, and the session ends when the file ends

#### Scenario: File replay as fast as possible
- **WHEN** the user runs a session from an audio file as fast as possible
- **THEN** segment timestamps still reflect positions in the file, not the wall clock
