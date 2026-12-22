# live-captions

## Purpose

Shows the user what is being said, translated into Vietnamese, in a small window that stays visible next to the meeting, video or livestream they are following, and gives the user control over starting and stopping a session.

## ADDED Requirements

### Requirement: Floating caption window
The client SHALL show captions in a window that stays on top of other windows, including full-screen windows, and is visible on every desktop space.
The caption window SHALL NOT take keyboard focus away from the application the user is working in.

#### Scenario: Video or meeting in full screen
- **WHEN** a video player or a meeting application is in full-screen mode and a session is live
- **THEN** the caption window is visible on top of it

#### Scenario: Focus stays with the other application
- **WHEN** a new caption appears while the user is typing in another application
- **THEN** the typing continues in that application without interruption

### Requirement: Translated captions
The caption window SHALL show the Vietnamese translation of each final segment of the playback source (`system` or `app`) as soon as it is available.
When the engine sends the words of a translation as they are produced, the newest caption SHALL grow with them, by whole words.
The window SHALL show the most recent captions, three lines by default, and older captions SHALL scroll out.

#### Scenario: Translation arrives
- **WHEN** the translation of a segment of the playback source arrives
- **THEN** it is shown in the caption window as the newest caption

#### Scenario: Translation grows word by word
- **WHEN** the first words of a translation arrive
- **THEN** they are shown at once as the newest caption, and the following words are added to its end

#### Scenario: Window is full
- **WHEN** a new caption arrives and the window already shows the maximum number of lines
- **THEN** the oldest caption leaves the window and the others keep their text

### Requirement: Optional original text
The caption window SHALL be able to show the English original together with the translation, and the user SHALL be able to switch this on and off.
When the original is shown, partial text SHALL be displayed while the speaker is talking and SHALL look different from final text.

#### Scenario: Original text shown live
- **WHEN** showing the original is switched on and a speaker is in the middle of a sentence
- **THEN** the partial English text is shown and updated in place, in a style that marks it as not final

#### Scenario: Original text hidden
- **WHEN** showing the original is switched off
- **THEN** only Vietnamese captions are shown

### Requirement: Stable caption rendering
Text that has been shown as final SHALL NOT change afterwards.
Updates of partial text SHALL replace the previous partial text in place.
The end of the newest caption SHALL always be inside the window, at any window size.
Captions already shown SHALL stay where they are while the newest text fits below them; when it does not fit, they SHALL glide up together, and they SHALL NOT move down again.

#### Scenario: Partial text is revised
- **WHEN** a later partial event changes the unstable end of the current text
- **THEN** only that part of the display changes and the captions above it stay where they are

#### Scenario: Newest caption does not fit
- **WHEN** a new caption arrives and there is no room for it below the captions already shown
- **THEN** the captions glide up until the whole new caption can be read

### Requirement: Fallback when a translation is missing
When the translation of a segment fails, the caption window SHALL show the English original of that segment, marked as not translated.

#### Scenario: Translation failed
- **WHEN** a translation event with a failure reason arrives for a segment
- **THEN** the English text of that segment is shown with a marker that it was not translated

### Requirement: Source selection for captions
By default the caption window SHALL show only the playback source.
The user SHALL be able to choose to show the `mic` source as well.

#### Scenario: Default sources
- **WHEN** microphone capture is on and the user speaks with default caption settings
- **THEN** the user's own speech is saved in the transcript but not shown in the caption window

### Requirement: Adjustable and remembered appearance
The user SHALL be able to move and resize the caption window and to change its font size and opacity.
The client SHALL remember these settings between runs.

#### Scenario: Position remembered
- **WHEN** the user moves the caption window, quits the application and starts it again
- **THEN** the caption window appears at the same position and size as before

### Requirement: Session start and stop controls
The user SHALL be able to start and stop a session from the application's menu and from the command line.
When starting, the user SHALL be able to choose the playback source (all system audio or one application) and whether the microphone is included.
Stopping a session SHALL finalise its transcript.

#### Scenario: Start from the menu
- **WHEN** the user chooses to start a session from the application's menu
- **THEN** capture starts, the caption window appears and the status shows the session as live

#### Scenario: Stop from the menu
- **WHEN** the user chooses to stop the session
- **THEN** capture stops, the transcript is finalised and the location of the saved transcript is offered to the user

### Requirement: Status display
The client SHALL show the state of interpretation at all times during a session: live, reconnecting, running on a fallback engine, or stopped by an error.
The status SHALL include the name of the engine endpoint in use.

#### Scenario: Engine connection lost
- **WHEN** the connection to the engine is lost during a session
- **THEN** the status changes to reconnecting within 10 seconds, and to live with the fallback endpoint's name once captions resume

### Requirement: End-to-end caption latency
On the reference hardware, the Vietnamese caption of a segment SHALL be visible within 1.5 seconds (median) and 3.5 seconds (95th percentile) of the end of that segment's speech with the GPU server profile, and within 3.5 and 7.0 seconds with the local profile.

#### Scenario: Latency measured end to end
- **WHEN** the evaluation set is replayed at real-time pace through the complete client and engine on the reference hardware
- **THEN** the measured time from the end of a segment's speech to the display of its caption is within the limits for that profile
