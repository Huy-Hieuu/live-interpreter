# speech-recognition

## Purpose

Turns streamed English speech into readable text quickly: unstable partial text while someone is still speaking, and stable final segments with timestamps once a sentence or clause is complete.

## ADDED Requirements

### Requirement: Streaming English recognition
The engine SHALL recognise English speech from the audio of a stream and SHALL produce text with punctuation and capitalisation.
Text SHALL become available while the speaker is still talking, not only after they stop.

#### Scenario: Text appears during speech
- **WHEN** a speaker talks continuously for 10 seconds
- **THEN** partial text for that speech is produced before the speaker stops

#### Scenario: Punctuated output
- **WHEN** a speaker says two sentences
- **THEN** the final text contains sentence-ending punctuation and capitalised sentence starts

### Requirement: Segment boundaries
The engine SHALL close a segment at the end of a sentence or at a pause in speech.
The full stop of a title, an initial or a dotted abbreviation SHALL NOT count as the end of a sentence.
A final segment SHALL NOT cover more than 15 seconds of speech; longer uninterrupted speech SHALL be cut at the most recent clause boundary available.

#### Scenario: Sentence end closes a segment
- **WHEN** a speaker ends a sentence and continues with the next one
- **THEN** the first sentence is delivered as its own final segment without waiting for a pause

#### Scenario: Abbreviation inside a sentence
- **WHEN** a speaker says "Dr. Smith comes at 3 p.m. on Monday."
- **THEN** it is delivered as one final segment

#### Scenario: Pause closes a segment
- **WHEN** a speaker stops talking for 600 ms
- **THEN** the open segment is finalised

#### Scenario: Long speech without sentence end
- **WHEN** a speaker talks for 40 seconds without a detectable sentence end
- **THEN** the speech is delivered as several final segments, none longer than 15 seconds

### Requirement: No text for non-speech audio
The engine SHALL NOT produce segments for audio that contains no speech, such as silence, background noise, music or sound effects.

#### Scenario: Silence
- **WHEN** a stream receives 60 seconds of silence
- **THEN** no partial or final segment is produced

#### Scenario: Music without speech
- **WHEN** a video plays 30 seconds of instrumental music between two spoken parts
- **THEN** no segment is produced for the music

### Requirement: No lost or repeated words between segments
Every recognised word SHALL appear in exactly one final segment.
Words SHALL NOT be dropped or repeated where one segment ends and the next begins.

#### Scenario: Continuous speech split into segments
- **WHEN** continuous speech is split into several final segments
- **THEN** joining the final segments in order gives the same word sequence as recognising the whole audio at once, apart from normal recognition differences at the cut points

### Requirement: Segment time accuracy
The start and end time of a final segment SHALL be within 500 ms of the start and end of the corresponding speech in the audio.

#### Scenario: Timestamps match known utterance positions
- **WHEN** an evaluation stream built from utterances with known start and end positions is processed
- **THEN** for at least 95 percent of the utterances, the segments that cover the utterance start and end within 500 ms of its known positions

### Requirement: Recognition latency
On the reference hardware, the first partial text of an utterance SHALL appear within 1.5 seconds (median) of the start of speech with the GPU server profile, and within 2.5 seconds with the local profile.
A final segment SHALL be delivered within 1.0 second (median) and 2.0 seconds (95th percentile) of the end of its speech with the GPU server profile, and within 2.0 and 4.0 seconds with the local profile.

#### Scenario: Latency measured on the evaluation set
- **WHEN** the evaluation set is replayed at real-time pace against an engine on the reference hardware
- **THEN** the measured first-partial and final latencies are within the limits for that profile

### Requirement: Recognition accuracy
On the public English evaluation set, the word error rate of the final segments SHALL be at most 8 percent with the GPU server profile and at most 10 percent with the local profile.
The word error rate SHALL NOT be more than 1 percentage point worse than the committed baseline for the same profile.

#### Scenario: Accuracy measured on the evaluation set
- **WHEN** the evaluation set is processed and the final text is compared with the reference transcripts
- **THEN** the word error rate is within the limit for that profile and within 1 percentage point of the committed baseline

### Requirement: Stable behaviour in long sessions
Recognition latency and engine memory use SHALL NOT grow with the length of a stream.

#### Scenario: Three hour stream
- **WHEN** a stream carries speech with natural pauses for 3 hours
- **THEN** the final latency in the last 10 minutes is within the same limits as in the first 10 minutes, and engine memory use has stopped growing

### Requirement: Graceful behaviour under overload
When the engine cannot keep up with real time, it SHALL first reduce how often it sends partial events, and SHALL keep delivering complete final segments.
The engine SHALL report the growing lag in its statistics events.

#### Scenario: Engine temporarily too slow
- **WHEN** recognition takes longer than real time for 30 seconds
- **THEN** partial events become less frequent, every word still appears in a final segment, and statistics events report the lag
