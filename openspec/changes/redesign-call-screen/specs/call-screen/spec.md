# call-screen

## Purpose

Lets the user of the live app read along during a call: what both sides said, in order, and the words to say now, each in a place that he does not have to look for.

## ADDED Requirements

### Requirement: The call as one conversation
While the app listens or is paused, it SHALL show the words of both sides as one conversation, in the order in which they were begun, with the newest at the lower edge.
The messages of the client SHALL stand on the left and those of the user on the right, in different colours, so that no label is needed.

#### Scenario: Quick turns
- **WHEN** the client and the user speak in short turns
- **THEN** each turn is a message of its own, in the order in which it was begun

#### Scenario: Own words are recognised late
- **WHEN** a sentence of the user is recognised only after the client has begun to speak again
- **THEN** it stands above the words that the client began after it

### Requirement: Messages follow sentences
What one speaker says in a row SHALL be one message until a sentence ends after at least 60 letters, and a new message SHALL begin after 240 letters at the latest.
At the default window size of 440 by 760 points, at least 5 messages of up to 60 letters each SHALL be in view without scrolling.
The newest 80 messages SHALL stay on the screen.

#### Scenario: Long explanation
- **WHEN** the client speaks for a long time without a break
- **THEN** the explanation is shown as several messages that end where sentences end

### Requirement: Vietnamese to understand, English to say
A message of the client SHALL lead with its Vietnamese meaning, and the words to say SHALL lead with English.
The other language SHALL be smaller and less strong.
The English of the client SHALL be in view for the newest message of the client, and one press away for earlier ones.
A meaning that can still change SHALL look different from a settled one, and a meaning that did not come SHALL be named, with the English kept in view.

#### Scenario: Earlier message
- **WHEN** the client begins a new message
- **THEN** the message before it no longer shows its English, and a press on it shows the English again

#### Scenario: Meaning is still coming
- **WHEN** the client is in the middle of a sentence
- **THEN** the meaning so far is shown lighter, and gets the strength of the rest when it is settled, in the same place and size

#### Scenario: Meaning did not come
- **WHEN** no meaning could be made for a sentence
- **THEN** the screen says so at that sentence and keeps its English in view

### Requirement: One place for the words to say
The words to say SHALL have one place of one size next to the newest words of the conversation: below them, or to their right in a window that is low and wide or large.
At the default window size, words to say of up to 100 letters SHALL fit in the place together with their Vietnamese meaning.

#### Scenario: New suggestion
- **WHEN** a new suggestion takes the place of the one before it
- **THEN** the place keeps its position and its size, and the conversation does not move

### Requirement: The words to say name their moment
The place of the words to say SHALL quote the message of the client that the words answer, and that message SHALL carry a mark.
The kind of moment (a question, a warning, the user's own sentence, a way to go on) SHALL be shown by a title and a colour, never by the size of the words.
Words that the conversation has left behind SHALL stay where they are, much less strong, until new ones take their place.

#### Scenario: Words are over
- **WHEN** the user has given the answer, or the conversation has gone on
- **THEN** the words stay in their place, much less strong, and the title says that there are no new words yet

#### Scenario: Warning
- **WHEN** the words to say warn of a risk, a misunderstanding or a contradiction with the notes
- **THEN** the place names the kind of warning and its reason, in a colour that the other kinds do not use

#### Scenario: Words are being prepared
- **WHEN** the user asks for words and they are not there yet
- **THEN** the place says that it is thinking and keeps the last words, less strong, and it stops waiting by itself after 12 seconds

### Requirement: Earlier suggestions take no room
A suggestion that was replaced, or that came too late, SHALL take no room on the screen until the user asks for it at the message it was for.

#### Scenario: Suggestions of an earlier message
- **WHEN** the user presses the mark beside a message that has earlier suggestions
- **THEN** they are shown below that message, and the words to say stay as they are

### Requirement: What is read stands still
While the window keeps its size, text on the screen SHALL NOT change its size or weight, and the words to say SHALL NOT move.
A message of the client SHALL get at least 40 points of free room below it when it begins, and SHALL grow into that room without moving the messages above it.
When the user has scrolled back, the conversation SHALL stand still whatever comes in, and one button SHALL bring back the newest words.

#### Scenario: Client goes on speaking
- **WHEN** the newest message of the client grows by less than the free room below it
- **THEN** no other text on the screen moves

#### Scenario: Reading back
- **WHEN** the user has scrolled up and new words come in
- **THEN** the text in view stays where it is, a button says that there are new words, and one press on it shows the newest words again

### Requirement: States that cannot be missed
A paused call, lost sound of the client, late words and a model that cannot be reached SHALL each be said in words, in a colour that the conversation does not use.
At the beginning of a call the conversation and the place of the words to say SHALL each say what will appear there.
The controls SHALL be smaller and less strong than the conversation and the words to say.

#### Scenario: Call is paused
- **WHEN** the user pauses the call
- **THEN** the top row changes its colour and says that the microphone is off, and the button that resumes is the strongest control on the screen

#### Scenario: Before the first words
- **WHEN** the call has begun and nobody has spoken yet
- **THEN** the conversation says that the client was not heard yet, and the place of the words to say says what it is for

### Requirement: Every window size, light and dark
From 340 by 300 points up to the whole display, in the light and in the dark appearance, the words to say SHALL be in view, and no text SHALL overlap other text.
From 340 by 420 points on, the newest message of the conversation SHALL be in view too.
Every text SHALL have a contrast of at least 4.5 to 1 against what is behind it.

#### Scenario: Narrow window
- **WHEN** the window is 340 points wide
- **THEN** the conversation and the words to say are both in view, and no text overlaps

#### Scenario: Low and wide window
- **WHEN** the window is at least 640 points wide and at most 520 points high
- **THEN** the conversation stands on the left and the words to say on the right, with their lower edges in one line

### Requirement: The screen can be tried without a call
The page SHALL be able to play an invented call with the events and the timing that the app sends, without a call, a microphone or a model.

#### Scenario: Invented call
- **WHEN** the page is opened with the request for the invented call
- **THEN** it plays a call of about 5 minutes that has quick turns, a long explanation, each kind of warning, a late answer, lost sound, late words, a pause and a typed sentence
