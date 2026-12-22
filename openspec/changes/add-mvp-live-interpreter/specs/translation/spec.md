# translation

## Purpose

Translates each final English segment into natural Vietnamese, fast enough to be read as a live caption and complete enough to be kept as reference material.

## ADDED Requirements

### Requirement: Vietnamese translation of final segments
The engine SHALL translate the text of every final segment from English to Vietnamese.
The translation SHALL contain only the Vietnamese rendering of the segment, with no explanations, notes or repetition of the English text.

#### Scenario: Sentence is translated
- **WHEN** a final segment with an English sentence is produced
- **THEN** a Vietnamese translation of that sentence is produced for the same segment

#### Scenario: Output is translation only
- **WHEN** a segment is translated
- **THEN** the result contains no preamble, no commentary and no quotation of the source text

### Requirement: Translation by meaning
A translation SHALL say what the speaker means in natural spoken Vietnamese that a viewer understands at one read, instead of following the English word by word.
Idioms and phrasal verbs SHALL be translated by their meaning.
Fillers and false starts SHALL be left out; every other point, including every negation, SHALL be kept.

#### Scenario: Idiom in recognised speech
- **WHEN** a segment contains fillers and an idiom
- **THEN** the translation gives the meaning of the idiom in natural Vietnamese and leaves the fillers out

### Requirement: Faithful rendering of facts
A translation SHALL keep numbers, dates, amounts, product names, people's names and technical terms from the source segment.
A translation SHALL NOT add information that is not in the source segment.

#### Scenario: Numbers and names are kept
- **WHEN** a segment mentions a date, an amount of money and a product name
- **THEN** the translation contains the same date, the same amount and the same product name

#### Scenario: Very short segment
- **WHEN** a segment contains a single word such as a greeting or an acknowledgement
- **THEN** the translation is equally short and adds nothing

### Requirement: Use of preceding context
When translating a segment, the engine SHALL take the preceding segments of the same stream into account, so that pronouns, terms and unfinished sentences are translated consistently.
The engine SHALL NOT repeat the translation of the context in the translation of the current segment.

#### Scenario: Sentence split over two segments
- **WHEN** one sentence is split into two consecutive segments
- **THEN** the translation of the second segment continues the first one and does not repeat it

#### Scenario: Consistent term
- **WHEN** the same technical term appears in two consecutive segments
- **THEN** it is rendered the same way in both translations

### Requirement: Translation latency
On the reference hardware, the translation of a segment SHALL be delivered within 0.5 seconds (median) and 1.5 seconds (95th percentile) of its final event with the GPU server profile, and within 1.5 and 3.0 seconds with the local profile.

#### Scenario: Latency measured on the evaluation set
- **WHEN** the evaluation set is replayed at real-time pace against an engine on the reference hardware
- **THEN** the measured translation latency is within the limits for that profile

### Requirement: Translation model stays loaded
The engine SHALL ask for the translation model to be loaded when a stream opens, and SHALL keep it loaded while the stream is open, also when nobody speaks for minutes.

#### Scenario: Long silence
- **WHEN** a stream carries no speech for longer than the translation server keeps an unused model
- **THEN** the next segment is translated without waiting for the model to load

### Requirement: Translation quality
On the public English to Vietnamese evaluation set, the chrF score of the translations SHALL be at least 50 for both profiles.
The chrF score SHALL NOT be more than 1 point below the committed baseline for the same profile.

#### Scenario: Quality measured on the evaluation set
- **WHEN** the evaluation set is translated and compared with the reference translations
- **THEN** the chrF score is at least 50 and within 1 point of the committed baseline

### Requirement: Translation time limit
The time limit of a translation SHALL count from the final event of its segment, including the time the segment waits for earlier translations.
A translation whose first words arrive within the time limit MAY take up to 1 second more to finish, because the user is already reading it.

#### Scenario: Translation has begun when the time limit ends
- **WHEN** the first words of a translation arrive within the time limit and the rest within 1 second after it
- **THEN** the whole translation is delivered

#### Scenario: Translation has begun but does not end
- **WHEN** the words of a translation still arrive 1 second after the time limit
- **THEN** the translation is reported as failed and the next segment is translated

### Requirement: Recognition continues when translation fails
A failed or late translation SHALL NOT delay or stop speech recognition.
When the translation of a segment fails or takes longer than its time limit, the engine SHALL report the failure for that segment and SHALL still try to translate the following segments.

#### Scenario: Translation model stops answering
- **WHEN** the translation model stops answering during a stream
- **THEN** final segments keep arriving, each affected segment gets a translation event with a failure reason, and no segment waits longer than the time limit

#### Scenario: Translation model recovers
- **WHEN** the translation model answers again
- **THEN** the following segments are translated normally

### Requirement: Engine start without a translation model
The engine SHALL start and serve streams when its translation model is unavailable at start-up.
In that state the engine SHALL report that translation is unavailable in its health check and in the ready message of each stream.

#### Scenario: Translation model not running at start-up
- **WHEN** the engine starts and cannot reach its translation model
- **THEN** the engine becomes ready, reports translation as unavailable, and streams receive final segments with failed translation events
