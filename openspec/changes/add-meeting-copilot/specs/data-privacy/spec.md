# data-privacy

## MODIFIED Requirements

### Requirement: Processing only on user-controlled machines
Session audio SHALL be sent only to the engine endpoints that the user has configured.
Session text SHALL be sent only to those endpoints, to the model servers that the user has configured, and, while the copilot is switched on, to the one copilot provider the user agreed to.
The product SHALL NOT send session audio to any third-party service, and SHALL NOT send session text to a third-party service while the copilot is off or uses a local model.

#### Scenario: Session with the default configuration
- **WHEN** a session runs with the default configuration
- **THEN** all network connections that carry session audio or text stay on the local machine

#### Scenario: Session with a GPU server
- **WHEN** a session runs with a GPU server endpoint configured
- **THEN** session audio and text are sent only to that endpoint and to no other remote address

#### Scenario: Copilot with a local model
- **WHEN** a session runs with the copilot on and a model on this Mac
- **THEN** all network connections that carry session audio or text stay on the local machine

#### Scenario: Copilot with a cloud model
- **WHEN** a session runs with the copilot on and a cloud provider the user agreed to
- **THEN** text is sent to that provider and to no other third party, and no audio leaves the machines the user controls

## ADDED Requirements

### Requirement: The privacy check covers the copilot
The privacy check of the project SHALL verify the network destinations of a copilot session, including those of a configured command.

#### Scenario: Unexpected destination
- **WHEN** a copilot session contacts a remote address that is neither a configured endpoint nor the agreed provider
- **THEN** the privacy check fails and names the address

### Requirement: Invented scenarios only
Scenarios, examples and expected answers in the repository SHALL be invented, and SHALL NOT quote or paraphrase a real call or real notes.

#### Scenario: New scenario is added
- **WHEN** a contributor adds a meeting scenario
- **THEN** its people, organisations and figures are fictional, and the file says so
