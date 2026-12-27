# interpretation-stream

## Purpose

Defines the single streaming contract between a client and an interpretation engine: one stream carries the audio of one source in, and partial, final and translated text segments out.
The same contract is used whether the engine runs on the user's Mac or on a GPU server, so the client does not need to know which one it is talking to.

## ADDED Requirements

### Requirement: Stream start and negotiation
A client SHALL open a stream by stating the protocol version, the audio format, the source and target languages, and the timeline offset of the first audio it will send.
The engine SHALL answer with a ready message that identifies the engine (version, profile, recognition model, translation model), or with an error that explains why the stream is refused.

#### Scenario: Stream accepted
- **WHEN** a client starts a stream with a supported protocol version, 16 kHz mono 16-bit PCM audio, source language English and target language Vietnamese
- **THEN** the engine answers with a ready message that carries a stream identifier and the engine identity

#### Scenario: Unsupported protocol version
- **WHEN** a client starts a stream with a protocol version the engine does not support
- **THEN** the engine answers with a fatal error with code `unsupported_protocol` and closes the stream

#### Scenario: Unsupported language pair
- **WHEN** a client asks for a language pair the engine does not offer
- **THEN** the engine answers with a fatal error with code `unsupported_language` and closes the stream

### Requirement: Streaming audio input
After the ready message, the engine SHALL accept audio as a continuous sequence of binary chunks of any length.
The engine SHALL support a single stream that lasts at least 4 hours.

#### Scenario: Chunks of different sizes
- **WHEN** a client sends the same audio once in 20 ms chunks and once in 500 ms chunks
- **THEN** both streams produce final segments with the same text

#### Scenario: Audio before ready
- **WHEN** a client sends audio before it has received the ready message
- **THEN** the engine answers with a fatal error with code `protocol_violation` and closes the stream

### Requirement: Partial segment events
While a segment is still open, the engine SHALL send partial events that carry the segment number, its time range so far, the full current text and the length of the stable prefix.
Each partial event SHALL replace the previous partial event of the same segment.
Text inside the stable prefix SHALL NOT change in later events of that segment.

#### Scenario: Partial text grows while someone speaks
- **WHEN** a speaker is in the middle of a sentence
- **THEN** the client receives successive partial events for the same segment number, each with the full current text

#### Scenario: Stable prefix does not change
- **WHEN** a partial event reports a stable prefix of N characters
- **THEN** the first N characters of every later partial event and of the final event of that segment are the same

### Requirement: Final segment events
The engine SHALL send exactly one final event for every segment, carrying the segment number, its start and end time and its text.
Final text SHALL be immutable.
Segment numbers SHALL increase by one within a stream, and the time ranges of final segments SHALL NOT overlap.

#### Scenario: Segment is finalised
- **WHEN** the speaker finishes a sentence
- **THEN** the client receives one final event for that segment and no later event changes its text or time range

#### Scenario: Segments are ordered
- **WHEN** a stream produces several final segments
- **THEN** their segment numbers are consecutive and each segment starts at or after the end of the previous one

### Requirement: Translation events
For every final segment of a stream that asked for translation, the engine SHALL send exactly one translation event that refers to the segment number and carries either the translated text or a failure reason.
A translation event SHALL arrive after the final event of its segment, and translation events SHALL arrive in segment order.

#### Scenario: Translation follows its segment
- **WHEN** a final event for segment 7 has been sent
- **THEN** a translation event for segment 7 follows, and it arrives before the translation event for segment 8

#### Scenario: Translation fails
- **WHEN** the translation of a segment cannot be produced
- **THEN** the engine sends a translation event for that segment with a failure reason instead of text

### Requirement: Words of a translation in progress
Between the final event and the translation event of a segment the engine MAY send the words of the translation as they are produced, in optional events that a client can ignore.
The translation event SHALL carry the whole text and SHALL replace those words.

#### Scenario: Words arrive before the whole translation
- **WHEN** the translation model produces its answer word by word
- **THEN** the client receives the words in order after the final event, and then one translation event with the whole text

### Requirement: Session timeline timestamps
All times in events SHALL be in milliseconds on the client's session timeline, computed as the timeline offset given at stream start plus the position in the stream's audio.
The engine SHALL derive positions from the amount of audio received, not from the wall clock.

#### Scenario: Offset is applied
- **WHEN** a stream starts with a timeline offset of 600000 ms and speech begins 5 seconds into the stream's audio
- **THEN** the segment for that speech starts at about 605000 ms

#### Scenario: Faster than real time input
- **WHEN** a client sends 60 seconds of audio in 5 seconds
- **THEN** segment times still span the 60 seconds of audio

### Requirement: Committed position
The engine SHALL report a committed position: the timeline position before which all audio has either been covered by final segments or been judged to contain no speech.
The committed position SHALL be carried by every final event and every statistics event, and SHALL never decrease.

#### Scenario: Committed position advances through silence
- **WHEN** a stream receives 30 seconds of silence
- **THEN** a statistics event reports a committed position that has advanced through the silence

#### Scenario: Committed position follows finals
- **WHEN** a final event is sent for a segment that ends at time T
- **THEN** the committed position it carries is at least T

### Requirement: Orderly stop
When the client asks to stop, the engine SHALL finalise the open segment, deliver all outstanding translation events, and then send a closed message.
The closed message SHALL be sent within 10 seconds of the stop request.

#### Scenario: Stop in the middle of a sentence
- **WHEN** a client asks to stop while a segment is still open
- **THEN** the engine sends the final event and the translation event of that segment before the closed message

### Requirement: Structured errors
The engine SHALL report problems as error events that carry a stable code, a human-readable message and a flag that says whether the error is fatal.
After a fatal error the engine SHALL close the stream; after a non-fatal error the stream SHALL continue.

#### Scenario: Non-fatal error
- **WHEN** the engine reports a non-fatal error
- **THEN** the stream stays open and later audio is still processed

#### Scenario: Fatal error
- **WHEN** the engine reports a fatal error
- **THEN** the engine sends a closed message and ends the stream

### Requirement: Stream statistics
The engine SHALL send a statistics event at least every 5 seconds while a stream is open.
The event SHALL carry the position of the audio received so far, the committed position, the processing lag and recent processing times for recognition and translation.
Statistics events SHALL NOT contain transcript text.

#### Scenario: Statistics during silence
- **WHEN** a stream is open and nobody speaks for 20 seconds
- **THEN** the client still receives statistics events at least every 5 seconds

### Requirement: Explicit gap reporting
If the engine discards audio that it has received, it SHALL send a gap event with the discarded time range and a reason.
The engine SHALL NOT discard audio silently.

#### Scenario: Engine sheds load
- **WHEN** the engine discards audio because it has fallen too far behind
- **THEN** the client receives a gap event that covers exactly the discarded time range

### Requirement: Engine health check
The engine SHALL offer a health check that can be called without opening a stream.
It SHALL report whether the engine is loading or ready, its version and profile, its recognition and translation models, whether translation is available, and the number of open streams.

#### Scenario: Engine still loading models
- **WHEN** the health check is called while models are loading
- **THEN** it reports the state `loading` and the engine does not accept streams yet

#### Scenario: Engine ready
- **WHEN** the health check is called after start-up has finished
- **THEN** it reports the state `ready` together with the engine identity

### Requirement: Isolated concurrent streams
The engine SHALL serve several streams at the same time.
Text, audio and context of one stream SHALL never appear in another stream.

#### Scenario: Two streams with different audio
- **WHEN** two streams carry different audio at the same time
- **THEN** each stream receives only segments and translations of its own audio

### Requirement: Access control for remote engines
An engine that listens on a network address other than the local loopback SHALL require a shared secret from the client and SHALL refuse streams that do not present it.
An engine SHALL refuse to start on a non-loopback address when no secret is configured.

#### Scenario: Missing secret
- **WHEN** a client without the secret tries to open a stream on an engine that listens on a non-loopback address
- **THEN** the engine refuses the stream and processes no audio

#### Scenario: Unsafe start refused
- **WHEN** an engine is started on a non-loopback address with no secret configured
- **THEN** the engine exits with an error that explains the missing secret

### Requirement: Same contract on every backend
An engine SHALL honour this contract in the same way whichever profile it runs, so that one contract test suite passes unchanged against the local profile and against the GPU server profile.

#### Scenario: Contract suite against both profiles
- **WHEN** the contract test suite is run against an engine with the local profile and against an engine with the GPU server profile
- **THEN** all tests pass in both runs without profile-specific test code
