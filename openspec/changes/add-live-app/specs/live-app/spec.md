# live-app

## Purpose

Gives a Vietnamese speaker one window for a call with an English-speaking client: it shows what the client says and means, says when it cannot hear, and leaves nothing running afterwards.

## ADDED Requirements

### Requirement: One app for a call
The user SHALL be able to open the live app with one command and to choose the notes of a client, or none, before the call.
The app SHALL show at all times whether it is ready, starting, listening, paused or stopped.
The microphone and the sound of the Mac SHALL be captured only while it is starting or listening.

#### Scenario: Pause and go on
- **WHEN** the user pauses a call and resumes it later
- **THEN** nothing is captured in between, and the call goes on in the same transcript

#### Scenario: Call is stopped
- **WHEN** the user stops the call
- **THEN** capture ends, the app says that the microphone is off, and the saved transcript can be opened from the app

### Requirement: Visible beside the call
The window SHALL stay visible above other applications, including those in full screen, on every desktop space.

#### Scenario: Call in full screen
- **WHEN** the call application is in full screen
- **THEN** the window of the live app stays visible above it

### Requirement: The client's words with their meaning
The app SHALL show each sentence of the client with its Vietnamese meaning, in the order in which it was spoken.
The English of a sentence SHALL be in view while its message is the newest of the client, and on request afterwards.
When recognition falls behind the speech, the app SHALL say so until it has caught up.

#### Scenario: Client says a sentence
- **WHEN** the client says a sentence
- **THEN** the sentence and its Vietnamese meaning are shown together

#### Scenario: Newest words are heard by the second recognition first
- **WHEN** the second recognition of the client has words that the first one does not have yet
- **THEN** they are shown at the end of the sentence, once, and the transcript keeps the sentence of the first one

#### Scenario: Words come late
- **WHEN** recognition falls behind and later catches up
- **THEN** the app says that words are late, and takes the message back afterwards

### Requirement: Lost sound of the client
When capture stops delivering data for more than 2 seconds, or the microphone changes, the app SHALL connect the sound again without help from the user.
When the Mac is silent while the client is heard in the microphone, the app SHALL first connect the sound again, and SHALL tell the user when that did not help.
Until the sound is back, the client's words SHALL be taken from the microphone and marked as such.

#### Scenario: Headset is connected during the call
- **WHEN** the microphone changes during a call
- **THEN** the sound is connected again and the call goes on

#### Scenario: Client is heard only by the microphone
- **WHEN** the Mac stays silent while the client's voice reaches the microphone
- **THEN** the app connects the sound again, says that it is lost, and shows the client's words from the microphone with their meaning

#### Scenario: Sound comes back
- **WHEN** the sound of the Mac returns
- **THEN** the message leaves by itself

#### Scenario: User speaks for a long time
- **WHEN** the user with headphones gives a long answer while the client is silent
- **THEN** no lost sound is reported

### Requirement: No sentence twice
When loudspeakers bring the client's voice into the microphone, the app SHALL show and save each sentence once, as the client's.

#### Scenario: Call through loudspeakers
- **WHEN** a sentence of the client arrives from the Mac and from the microphone
- **THEN** it is shown once as the client's, and the user's own answer is shown as the user's

### Requirement: Agreement before text is sent
Before text of a call is sent to a provider for the first time, the app SHALL name the provider and what it receives, and SHALL start only after the user agreed.
The agreement SHALL be kept for each provider.

#### Scenario: First call
- **WHEN** the user has not agreed to a provider yet
- **THEN** nothing is captured or sent before the user agrees, and later calls with the same provider do not ask again

### Requirement: The end of a call ends everything
When the app is closed, it SHALL turn off the microphone first, save the transcript, and end every process it started within 5 seconds.
When the part that translates and suggests ends unexpectedly, the app SHALL start it again up to 3 times and keep the call going.

#### Scenario: Window is closed during a call
- **WHEN** the user closes the window during a call
- **THEN** the microphone is off, the transcript is saved, and no process of the app is left

### Requirement: One user interface
The live app SHALL be the only window of the product.
All other commands SHALL work in the terminal alone.

#### Scenario: Session in the terminal
- **WHEN** the user starts a session with the terminal command
- **THEN** captions are printed in the terminal and no window opens

#### Scenario: Settings of the old window
- **WHEN** the configuration file still has a section for the removed caption window
- **THEN** the command stops with a message that names the section
