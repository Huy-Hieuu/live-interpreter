# text-model-access

## Purpose

Controls which text model the copilot uses, makes sure the user knows who receives the text of a call before any is sent, and keeps captions and transcript independent of that model.

## ADDED Requirements

### Requirement: Copilot is off by default
The copilot SHALL be off until the user switches it on.
While it is off, the product SHALL NOT contact a copilot model, and SHALL behave as it does without the copilot.

#### Scenario: Default configuration
- **WHEN** a session runs with the default configuration
- **THEN** no copilot model is contacted and no microphone is opened

### Requirement: Named recipient before the first use
Before the copilot runs for the first time with a model outside this Mac, the client SHALL name the provider, SHALL say that the text of the call and the chosen notes are sent there, and SHALL wait for the user's agreement.
It SHALL ask again when the recipient changes.

#### Scenario: First use of a cloud model
- **WHEN** the user switches the copilot on with a cloud model
- **THEN** the provider and what is sent are shown, and nothing is sent before the user agrees

#### Scenario: Another provider is configured
- **WHEN** the configuration names another provider than the one the user agreed to
- **THEN** the client asks again before it sends anything

#### Scenario: Local model
- **WHEN** the configured model runs on this Mac
- **THEN** the client says that the text stays on this Mac and no agreement is needed

### Requirement: Kinds of model
The user SHALL be able to choose by configuration a model server with the common chat interface, local or remote, a cloud provider with its own interface, or a command on this Mac that exchanges lines of JSON.
Changing the choice SHALL NOT change any other behaviour of the product.

#### Scenario: Same call with two kinds of model
- **WHEN** the same scenario is replayed with a local server and with a local command
- **THEN** both runs use the same rules for showing, checking and removing suggestions

### Requirement: Recipient of a command is declared
A configured command SHALL declare who receives the text it is given.
A command without this declaration SHALL be refused.

#### Scenario: Command without declaration
- **WHEN** the configuration names a command and does not say who receives the text
- **THEN** the session starts without the copilot, and the message names the missing setting

### Requirement: Keys only from the environment
Keys for a provider SHALL be read only from environment variables that the configuration names.
A key SHALL NOT appear in any log, message, metric or saved file.

#### Scenario: Key missing
- **WHEN** the environment variable of the key is not set
- **THEN** the message names the variable, and captions and transcript run without the copilot

### Requirement: Captions do not depend on the copilot
A failure or slowness of the copilot model SHALL NOT delay or stop captions, translation or the transcript.
The user SHALL see within 5 seconds that the copilot is not available, and it SHALL resume by itself when the model answers again.

#### Scenario: Provider fails during the call
- **WHEN** the provider returns errors for one minute in the middle of a session
- **THEN** captions and transcript continue, the copilot shows that it is not available, and it works again after that minute

### Requirement: Limited and reported use
The number of model requests SHALL be limited per hour.
When the limit is reached, the copilot SHALL stop acting on its own and SHALL still answer explicit requests.
The number of requests and their times SHALL be saved per session without any text.

#### Scenario: Limit reached
- **WHEN** the limit of requests per hour is reached
- **THEN** the user is told, no request is made without the user asking, and "help me now" still works
