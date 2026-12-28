# data-privacy

## ADDED Requirements

### Requirement: Sound of the live app stays on the Mac
The live app SHALL recognise speech on the Mac, SHALL NOT send sound to any other machine, and SHALL NOT write sound to disk.
It SHALL send text of the call and the notes only to the providers of the configured models, after the user agreed.

#### Scenario: Call with the live app
- **WHEN** a call runs in the live app
- **THEN** no sound leaves the Mac or is stored, and text goes only to the providers the user agreed to
