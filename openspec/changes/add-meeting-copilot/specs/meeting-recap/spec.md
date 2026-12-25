# meeting-recap

## Purpose

Turns a finished call into what is needed afterwards: what was decided, who promised what, what is still open, and a message the user can send.

## ADDED Requirements

### Requirement: Recap after the call
When a copilot session ends, the client SHALL write a recap with a short summary, the decisions, the promises of the user, the promises of the other side, and the open questions.
The user SHALL also be able to create the recap of an earlier session on request.

#### Scenario: Session ends
- **WHEN** the user stops a copilot session of one hour
- **THEN** the recap is available within 60 seconds with a cloud model, and the user is offered to open it

#### Scenario: Nothing was decided
- **WHEN** a call contains no decision
- **THEN** the recap says that no decision was found instead of inventing one

### Requirement: Every point has its source
Each decision, promise, open question and number in the recap SHALL link to the place in the call it comes from, with its time and the words that were said.
A point without a valid source SHALL NOT be written as fact.

#### Scenario: Checking a promise
- **WHEN** the user follows the link of a promise in the recap
- **THEN** the time and the spoken words behind that promise are shown

#### Scenario: Point without a source
- **WHEN** the model returns a decision that refers to no existing part of the transcript
- **THEN** the decision is left out, and the recap states how many points were left out

### Requirement: Draft follow-up message
The recap SHALL contain a short draft message to the other side in simple English, built only from points that are in the recap.
The client SHALL NOT send it.

#### Scenario: Message with promises
- **WHEN** the user promised to send an estimate by a day named in the call
- **THEN** the draft mentions the estimate and that day, and nothing that was not said

### Requirement: Private notes stay out of the message
The draft message SHALL NOT contain figures or marked phrases from private notes.

#### Scenario: Private price
- **WHEN** the private notes hold a lowest price that was not said in the call
- **THEN** the draft message does not contain it

### Requirement: Recap failure keeps the transcript
When the recap cannot be created, the transcript SHALL be saved as usual, and the user SHALL be told how to create the recap later.

#### Scenario: Provider not reachable after the call
- **WHEN** the model cannot be reached when the session ends
- **THEN** the transcript is saved, and a message names the command that creates the recap

### Requirement: Recap belongs to its session
The recap SHALL be stored with its session and SHALL be deleted with it.

#### Scenario: Session deleted
- **WHEN** the user deletes a session
- **THEN** its recap and its saved suggestions are deleted too
