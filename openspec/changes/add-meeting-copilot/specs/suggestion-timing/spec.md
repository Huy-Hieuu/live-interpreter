# suggestion-timing

## Purpose

Decides at each moment of a meeting whether the user needs help at all, and makes help arrive while it can still be used.
Silence is the default; every suggestion has to earn its place on the screen.

## ADDED Requirements

### Requirement: Turns instead of fragments
The copilot SHALL act on turns.
A turn is everything one side says until that side stops and leaves room for an answer.
A pause inside an unfinished sentence SHALL NOT end a turn, and consecutive recognised segments of one side SHALL belong to the same turn.

#### Scenario: Speaker pauses in mid-sentence
- **WHEN** the other side says "I wanted to ask about the", pauses for one second and continues with "export screen, is it ready?"
- **THEN** both parts are one turn, and no suggestion is shown before "is it ready?"

#### Scenario: User starts to answer
- **WHEN** the user starts to speak after the other side
- **THEN** the turn of the other side has ended

### Requirement: Reasons to show a suggestion
The copilot SHALL show a suggestion on its own only when the last turn of the other side contains a question or request to the user that needs thought, asks for something risky about money, deadline, scope, legal matters or free work, shows a misunderstanding, or contradicts known facts.

#### Scenario: Question to the user
- **WHEN** the other side asks the user how long a piece of work would take and stops
- **THEN** a suggestion that answers the question is shown

#### Scenario: Risky request phrased as a statement
- **WHEN** the other side says that the first week will of course be free of charge and stops
- **THEN** a suggestion is shown that responds to the request for free work

#### Scenario: Contradiction with the notes
- **WHEN** the other side states a monthly budget that differs from the one in the notes and stops
- **THEN** a suggestion is shown that politely names the difference

### Requirement: Reasons to stay silent
The copilot SHALL NOT show a suggestion for statements, stories, thinking aloud, short acknowledgements, greetings, checks of the connection, questions addressed to somebody else, or rhetorical questions.

#### Scenario: Long story
- **WHEN** the other side tells a story for three minutes without asking the user for anything
- **THEN** no suggestion is shown during those three minutes

#### Scenario: Simple social question
- **WHEN** the other side asks "Can you hear me?" or "How are you today?"
- **THEN** no suggestion is shown

### Requirement: Self-answered questions
When a speaker goes on and answers their own question, the copilot SHALL NOT show a suggestion for it.
A suggestion already on screen SHALL leave when the speaker answers the question.

#### Scenario: Speaker answers directly
- **WHEN** the other side says "So why did we pick this vendor? Because they were the only ones with support"
- **THEN** no suggestion is shown

### Requirement: Nothing new while the user speaks
The copilot SHALL NOT bring up a new suggestion while the user is speaking.
A suggestion that becomes ready while the user is already answering SHALL be discarded.

#### Scenario: User answers without help
- **WHEN** the user starts to answer before the suggestion is ready
- **THEN** the suggestion is not shown, then or later

### Requirement: Time to a readable suggestion
With a cloud model and the local recognition profile on the reference hardware, a suggestion shown on its own SHALL be completely readable within 1.5 seconds (median, to a tenth of a second) and 2.0 seconds (95th percentile) of the end of the other side's speech.
A suggestion that is not ready 5 seconds after the turn ended SHALL be discarded.

#### Scenario: Latency measured end to end
- **WHEN** the spoken scenarios are replayed at real-time pace through capture input, engine, model and window
- **THEN** the measured times from the end of speech to a readable suggestion are within the limits

#### Scenario: Slow model
- **WHEN** the model answers 6 seconds after the turn ended
- **THEN** nothing is shown for that turn

### Requirement: Early preparation stays invisible
The copilot SHALL start preparing while the other side is still speaking.
Preparation SHALL NOT be visible, and a prepared suggestion SHALL be shown only when it fits the complete turn.

#### Scenario: The turn changes direction
- **WHEN** a suggestion was prepared for the first half of a turn and the second half asks something else
- **THEN** the prepared suggestion is discarded and only one that fits the complete turn can be shown

### Requirement: Measured usefulness
On the held-out set of invented scenarios with a cloud model, at least 80 percent of the suggestions shown SHALL belong to a labelled moment, and at least 85 percent of the labelled moments SHALL get a suggestion.
In scenarios labelled as needing no help, no suggestion SHALL be shown.

#### Scenario: Scoring run
- **WHEN** the scoring command replays the held-out scenarios
- **THEN** it reports precision, recall, suggestions per 10 minutes and latency percentiles, and fails when a limit is missed

#### Scenario: Comparison with the prototype
- **WHEN** the scoring command runs the prototype's behaviour on the same scenarios
- **THEN** the report shows both results side by side, and the wording is judged without knowing which system produced it
