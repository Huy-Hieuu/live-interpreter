# Design: MVP live interpreter

This document explains how the MVP is built and why.
Motivation and scope are in `proposal.md`; the required behaviour is in `specs/`.
Where this document gives a number that a spec also gives, the spec is the source of truth.

## Context

### Problem

A Vietnamese speaker listens to spoken English on a Mac: an online meeting, a YouTube video, a recorded talk, a livestream.
They want to read what is being said in Vietnamese while it is being said, and keep a bilingual transcript afterwards.

Three things make this harder than "run Whisper, then translate":

1. **It is a stream.**
   Whisper-style models recognise fixed windows of audio, so live text needs a streaming policy on top, and translation has to work on short units to stay close to the speaker.
2. **It must run in two places.**
   The models must run on the user's Mac (Apple Silicon, no network needed) and on a GPU server (an H100 workspace, for better quality and lower latency), and the user should not notice which one is used except by quality.
3. **The audio is private.**
   Meetings in particular must not leave machines the user controls, and nothing recorded may ever end up in this public repository.

### Constraints

- The repository is new and empty; there is no legacy to migrate.
- One person uses the product at first; the design must not prevent more users or more GPU servers later.
- The client platform is macOS 14.2 or newer on Apple Silicon.
- The GPU server is a Linux machine with one NVIDIA H100 (80 GB), reached over a private network or an SSH tunnel.
  It may not offer Docker, so deployment cannot depend on containers.
- Implementation is done by a separate worker from `tasks.md`, so boundaries and contracts must be explicit.

### Terms

| Term | Meaning |
| --- | --- |
| Session | One run of the interpreter from start to stop. The unit for transcripts and history. A meeting, a video or a livestream is a session. |
| Source | Where audio comes from: `system` (everything the Mac plays), `app` (one chosen application) or `mic` (the user's microphone). A session has one playback source (`system` or `app`) and optionally `mic`. |
| Stream | One audio stream from one source to one engine, with the text events coming back. A session opens one stream per source. |
| Engine | The process that turns a stream of audio into segments and translations. It runs on the Mac or on the GPU server. |
| Profile | A named engine configuration: which recognition model and which translation model, on which hardware. |
| Endpoint | The address of a running engine, as seen by the client. |
| Segment | A sentence or clause of recognised speech with a time range. Partial while open, final when closed. |

### Prior art

These projects were studied for ideas.
None is forked or vendored.

| Project | What we take | What we do differently |
| --- | --- | --- |
| Dunebru/livecaptions | System audio without a virtual driver, floating overlay above full-screen windows, menu bar control. | Native Swift with Apple Translation cannot run on a GPU server. We keep the client thin and put models behind one contract. |
| KazKozDev/live-translation | MLX Whisper plus a local LLM through Ollama, voice activity detection, agreement-based streaming, sentence-level translation with context, hallucination filters. | It needs the BlackHole virtual driver and is one in-process script. We capture with Core Audio taps and separate client from engine. |
| collabora/WhisperLive | Server-mode streaming recognition over WebSocket, one loaded model shared by all connections. | Recognition only. We add translation, a committed position for loss-free failover, and a local profile of the same server. |
| QuentinFuxa/WhisperLiveKit | Streaming policies (LocalAgreement, SimulStreaming), multi-backend benchmarks on H100 and Apple Silicon. | See decision D5: we implement one small policy ourselves instead of depending on the whole kit. |
| armpro24-blip/MeetingBro | Transcript export and a history of past meetings. | Our unit is a session, not only a meeting. No summaries in the MVP. |
| kizuna-ai-lab/sokuji, baka3k/baka-trans | Confirmation that two-way voice translation needs a virtual microphone and speech synthesis. | Both are non-goals here: we produce captions and transcripts only. |

## Goals / Non-Goals

**Goals:**

- G1. Live Vietnamese captions for English speech from any audio playing on the Mac, with the latency limits in the specs.
- G2. A complete bilingual transcript per session, saved incrementally so a crash loses at most a second.
- G3. One engine program and one client program; local Mac or GPU server is a configuration value.
- G4. Automatic fallback from the GPU server to the local engine without losing speech.
- G5. No session audio or text leaves machines the user controls; audio is never written to disk.
- G6. A code structure with few, explicit seams: one wire protocol, two model ports, one audio source interface, one transcript store.
- G7. Every quality claim (accuracy, latency, stability) is measurable by a repeatable command on public data.

**Non-Goals:**

- Other language pairs, or translating Vietnamese speech into English.
- Speech synthesis, a virtual microphone, or any audio output.
- Speaker diarization inside one source.
  We only tell `mic` from playback.
- Summaries, action items, search across sessions, a session browser window.
- Clients for Windows, Linux, browsers or phones.
- Accounts, multi-tenant hosting, billing, a public service.
- Recording audio, even as an option.
- Synchronising captions with video playback, or delaying video to match captions.
- A signed and notarised macOS application bundle.
  The MVP runs from a terminal.

## Architecture

```mermaid
flowchart TB
    subgraph mac["Mac: client"]
        src["Audio sources<br/>audiotap helper: system or app<br/>mic: optional<br/>file: tests and eval"]
        ctl["Session controller"]
        link["Engine link<br/>replay buffer, failover"]
        ui["Caption window<br/>and menu"]
        store["Transcript store<br/>journal, Markdown, JSON"]
        src --> ctl
        ctl <--> link
        ctl --> ui
        ctl --> store
    end

    subgraph eng["Engine: same program on the Mac or on the GPU server"]
        ws["Stream server<br/>WebSocket, health"]
        vad["Voice activity<br/>detection"]
        asr["Transcriber port<br/>streaming recognition"]
        seg["Segmenter"]
        mt["Translator port"]
        ws --> vad --> asr --> seg --> mt
    end

    llm["LLM server, OpenAI-compatible<br/>Ollama on the Mac, vLLM on the GPU server"]

    link <-->|"stream protocol v1: PCM in, events out"| ws
    mt <--> llm
```

Events (partial, final, translation) flow back from the segmenter and the translator through the stream server to the client; the diagram leaves those arrows out to stay readable.

The system has three kinds of process:

1. **Client** (Mac): captures audio, talks to an engine, shows captions, saves the transcript.
   It contains no model code.
2. **Engine** (Mac or GPU server): the same Python program started with a different profile.
   It contains no user interface and no storage.
3. **LLM server** (next to the engine): an off-the-shelf OpenAI-compatible server used by the engine for translation.

The client and the engine meet only at the stream protocol.
On the Mac the client starts the engine as a child process and talks to it over the loopback interface; for the GPU server it talks to the same protocol over an SSH tunnel or a private network.
Both cases use the same code path.

The pipeline for one stream inside the engine:

```mermaid
sequenceDiagram
    participant C as Client link
    participant E as Engine stream
    participant A as Transcriber
    participant T as Translator
    C->>E: start (protocol, audio format, languages, offset)
    E-->>C: ready (engine identity)
    loop while audio arrives
        C->>E: PCM chunk
        E->>A: speech audio (after voice activity detection)
        A-->>E: confirmed words, tentative words
        E-->>C: partial (segment n, text, stable prefix)
    end
    Note over E: sentence end, pause or 15 s limit
    E-->>C: final (segment n, time range, text, committed position)
    E->>T: translate segment n with context
    T-->>E: Vietnamese text
    E-->>C: translation (segment n)
    C->>E: stop
    E-->>C: closed
```

## Alternatives considered

### A. Native Mac application with on-device frameworks

A Swift application that captures audio, runs recognition with a Core ML model and translates with Apple's Translation framework, in the style of Dunebru/livecaptions.

- Good: best Mac experience, one signed application, lowest idle cost, no Python on the Mac.
- Bad: nothing of it runs on the GPU server.
  The GPU path would be a second implementation in another language with different models, different behaviour and separate tests.
- Bad: Apple's Translation framework is Swift-only and cannot be evaluated or swapped on the server side.
- Verdict: rejected for the MVP.
  It fails goal G3.
  A native client remains possible later, because the stream protocol is language-neutral (see "Later, if needed").

### B. One Python process with in-process backends

A single Python application that captures audio, runs the models in the same process, and draws the overlay, in the style of KazKozDev/live-translation.
The GPU server is reached through a "remote backend" class that implements the same Python interface as the local one.

- Good: fewest moving parts on the Mac; no local socket; simple to start.
- Bad: two code paths for the same job (in-process and remote), so the local path and the GPU path can drift apart and must be tested separately.
- Bad: model inference shares a process with the user interface; a slow decode or a model crash freezes or kills the captions.
- Bad: fallback needs special handling, because "switch to local" means loading models into the user interface process in the middle of a session.
- Verdict: rejected, but close.
  It is simpler on day one and more complicated from the day the GPU server is added.

### C. Thin client and one engine service (recommended)

The client never runs models.
An engine process exposes one streaming protocol.
The same engine program runs on the Mac (started by the client as a child process) or on the GPU server; the only difference is the profile it loads.

- Good: one code path.
  "Local or GPU" is an address in a list, and fallback is "open the same protocol on the next address".
- Good: the contract can be tested once and run against any engine, on any machine.
- Good: a model crash cannot take down captions or the transcript, and the user interface never blocks on inference.
- Good: scaling out is ordinary: more engine processes behind any TCP load balancer, because an engine keeps no state beyond its open connections.
- Bad: the Mac runs two processes, and the client has to manage the child's life cycle (start, wait for ready, restart, stop).
- Bad: audio is serialised over a local socket.
  At 16 kHz mono 16-bit this is 32 kB per second per stream, which is negligible.
- Verdict: **recommended**.
  The extra cost is small and local; the benefit is that goals G3, G4 and G6 fall out of the structure instead of needing extra mechanisms.

## Decisions

### D1. Language and stack: Python everywhere, one small Swift helper

- **Decision**: Python 3.12 for the engine and the client, in one package with optional dependency groups.
  One Swift command-line helper of a few hundred lines captures system and application audio.
- **Why**: the model runtimes that matter here are Python-first on both platforms (MLX on Apple Silicon, CTranslate2 and vLLM on CUDA).
  With one language the protocol types, the configuration and the test tools are shared, and one worker can change both sides in one pull request.
  The client's own work is I/O and a small window, which Python handles well.
- **Why the Swift helper**: macOS offers system audio to applications only through native APIs with a real-time callback.
  Running that callback in Python would hold the interpreter lock on the audio thread and cause dropouts.
  The helper is isolated behind the audio source interface and has no other job.
- **Tooling**: `uv` for environments and lock file, `ruff` for lint and format, `pyright` for types, `pytest` for tests, GitHub Actions for CI.
- **Alternatives**: Swift client plus Python engine (two full code bases, see alternative A); TypeScript with Tauri or Electron for the client (a third language and a browser runtime for one small window); Rust or Go for the engine (the model libraries are not there).

### D2. One backend contract: the stream protocol

- **Decision**: the client depends on exactly one backend interface, the stream protocol, version 1.
  There is one client implementation of it (`EngineLink`) and one server implementation (the engine).
  "Local Mac backend" and "GPU server backend" are two engine profiles, not two client code paths.
- **Transport**: WebSocket.
  Text frames carry JSON control messages and events; binary frames carry raw PCM.
- **Why WebSocket**: bidirectional streaming over one TCP connection, works through SSH tunnels and reverse proxies, mature Python library on both sides, and a browser or a Swift client can speak it later.
- **Alternatives**: gRPC streaming (needs code generation and a toolchain for no gain at this size); WebRTC (built for lossy networks and browsers, far more machinery); plain HTTP chunking (not bidirectional).
- The full contract is in "Backend interface" below and in `specs/interpretation-stream/spec.md`.

### D3. Two model ports inside the engine

- **Decision**: inside the engine, models sit behind two narrow interfaces, `Transcriber` and `Translator`.
  Adapters are chosen by name from the profile and are imported only when selected, so the Mac never imports CUDA code and the server never imports MLX.
- **Why two and not one**: recognition and translation change for different reasons and at different speeds.
  Keeping them separate lets the GPU profile swap the translation model without touching recognition, and lets tests fake one while exercising the other.
- **Why not more**: voice activity detection, the streaming policy and the segmenter are engine logic, not backends.
  They are written once and shared by all profiles, which is what keeps local and GPU behaviour the same.

### D4. Recognition model: Parakeet on the Mac, Whisper on the GPU server

- **Decision**: NVIDIA Parakeet TDT 0.6B v2 through `parakeet-mlx` on the Mac; Whisper large-v3 through `faster-whisper` on the GPU server.
  The language is fixed to English.
- **Why**: both produce punctuation, casing and word timestamps, so one segmenter and one streaming policy serve both.
  Sentence punctuation in the output matters because the segmenter uses it to cut translation units.
  On the Mac, Parakeet made about a third fewer errors than Whisper large-v3-turbo on meeting audio (AMI), kept up with real time where Whisper fell behind, and holds fewer weights in memory (1.2 GB against 1.6 GB).
  Whisper large-v3 stays on the GPU server, where speed is not the limit, until an evaluation there says otherwise.
- **Alternatives**: Whisper large-v3-turbo through `mlx-whisper`, the first Mac default, stays available as an adapter.
  Parakeet TDT 0.6B v3 (multilingual) was slightly less accurate in English.
  Kyutai STT 1B made two to three times the errors of Parakeet.
  Apple's SpeechAnalyzer (macOS 26) needs a Swift helper and published English benchmarks put it behind Parakeet.
  whisper.cpp and WhisperKit run the same Whisper models as `mlx-whisper`.

### D5. Streaming policy: LocalAgreement, implemented once in the engine

- **Decision**: the engine implements the LocalAgreement-2 policy itself.
  For the open utterance it keeps an audio window, decodes the window again at a fixed step, and confirms the words on which two consecutive decodes agree.
  Confirmed words never change; unconfirmed words form the tentative tail of the partial text.
- **Adapter shape**: a Whisper adapter only provides `decode(audio, prompt) -> words with timestamps`.
  The policy, written once, turns any such function into a `Transcriber`.
- **Why build and not adopt**: the policy is about two hundred lines and well described in the literature.
  Our added value sits right next to it (segment cutting for translation, committed position, time accounting), so we need to own the code path.
  Depending on WhisperLiveKit would bring a large dependency tree with conflicting optional stacks and tie our wire contract to another project's internals.
- **Revisit when**: the evaluation harness shows our latency or accuracy clearly behind published numbers for the same model.
  Then a WhisperLiveKit-based or natively streaming adapter can be added behind the same port.
- **Voice activity detection**: Silero VAD (ONNX) runs before recognition.
  Silence and non-speech are never decoded, which removes most Whisper hallucinations and most of the compute.
  A small filter drops known hallucination phrases and low-confidence segments as a second line of defence.

### D6. Segmentation for translation

- **Decision**: the segmenter closes a segment when the confirmed text reaches sentence-ending punctuation, when voice activity detection reports a pause of 600 ms, or when the open segment reaches 15 seconds, in which case it cuts at the last confirmed clause boundary.
- **Why**: translation quality needs complete clauses; caption latency needs short units.
  Sentence or pause, with a hard limit, is the simplest rule that serves both.
- **Consequence**: after each cut, the audio window is trimmed to the end of the last confirmed word, so memory and decode time stay bounded however long the session is.

### D7. Translation: an LLM behind an OpenAI-compatible API

- **Decision**: one translation adapter that calls an OpenAI-compatible chat completions endpoint.
  On the Mac the endpoint is Ollama; on the GPU server it is vLLM.
  The adapter sends a fixed system prompt, the last two translated segment pairs as context, and the new segment, with temperature 0 and a hard time limit.
  The prompt asks for the meaning in everyday Vietnamese instead of a word-by-word translation; it is written in Vietnamese, because the small model then follows the English wording less.
  Technical terms stay in English unless Vietnamese has an exact, common word, because the small model otherwise invents one.
  Five or more fixed examples were tried and dropped: a blind comparison found no further gain.
  The background request that loads the model is the system prompt and nothing else: Ollama can continue only from the end of an earlier prompt with this model, and so it processes only the context and the new segment for each translation.
- **Why**: one adapter covers both platforms, because both servers speak the same API.
  An LLM uses context, keeps names and numbers, and produces more natural Vietnamese than sentence-level translation models.
  Model choice becomes configuration, so trying a new model needs no code.
- **Default models**: a 4B-class Gemma model on the Mac and a 26B-class or larger Gemma model on the GPU server (for example Gemma 4, which is Apache 2.0, or TranslateGemma, which is under the Gemma terms).
  The first evaluation runs (tasks 7.4 and 10.5) confirm or change these defaults; they are configuration, not design.
- **Alternatives**: NLLB-200 through CTranslate2 (fast and in-process, but no context, weaker Vietnamese, and non-commercial weights); Apple Translation (Swift only, Mac only); an in-process MLX LLM adapter (one process fewer on the Mac, but a second adapter to maintain).
- **Order and limits**: translations of one stream run one at a time, in segment order, because each uses the previous one as context.
  A translation that exceeds its time limit is reported as failed and the queue moves on.
  When its first words came in time, it gets 1 second more, so that text the user is reading is not taken away.
  The extra time is short because the following segments wait in the queue while their own limits run.

### D8. Audio capture: Core Audio taps in a helper process

- **Decision**: a Swift command-line helper, `audiotap`, creates a Core Audio process tap (macOS 14.2 or newer), converts to 16 kHz mono 16-bit PCM and writes it to standard output.
  With no argument it taps all system audio; with an application identifier it taps only that application's processes.
  The microphone is captured in Python with `sounddevice`.
  A file source replays audio files for tests and evaluation.
- **Why taps and not ScreenCaptureKit**: taps need only the "System Audio Recording" permission, not full "Screen Recording", and show no screen-recording indicator.
- **Why not a virtual driver (BlackHole)**: it needs an installer and manual output routing, and breaks volume control.
  It still works without code, because a virtual input device is just another input for the microphone source.
- **Interface**: every source implements `AudioSource` and yields frames of 100 ms with their position on the session timeline.
- **Permission attribution**: when started from a terminal, macOS attributes the permission to the terminal application.
  `li doctor` checks this and explains what to grant.

### D9. Client user interface: a Qt window and a menu bar item

- **Decision**: PySide6 for a frameless, translucent, always-on-top caption window and a menu bar item (start, stop, source, microphone, show original, recent sessions, quit).
  The window logic lives in a plain Python view model; Qt code only paints it.
- **Why**: Qt gives a proper always-on-top window, text rendering for Vietnamese, and a menu bar item with little code, and stays in Python.
  A few lines of PyObjC set the window level and behaviour so it stays above full-screen applications.
- **Alternatives**: a web page (cannot stay on top of other applications); Tk (poor text rendering and no translucent overlay); native AppKit through PyObjC only (more code for the same result).

### D10. Transcript storage: files, not a database

- **Decision**: one directory per session with an append-only journal as the source of truth, and Markdown and JSON exports generated from it.
  History is a directory scan.
- **Why**: an append-only file is the simplest crash-safe store, is readable with any tool, and is easy to back up or delete.
  A single user produces a few sessions per day; scanning a few hundred small files is instant.
- **Alternative**: SQLite (needed only for search across sessions, which is a non-goal).

### D11. Configuration: one TOML file

- **Decision**: one file, `~/.config/live-interpreter/config.toml`, read by both `li` (client) and `li engine`.
  It holds the ordered endpoint list, the engine profiles, capture defaults and caption settings.
  Command-line flags override it for one run; secrets come from environment variables named in the file.
- **Why**: the standard library reads TOML, both sides share one schema, and the GPU server uses the same file format with only the engine part filled in.

```toml
[client]
endpoints = ["gpu", "local"]        # order of preference; first ready one is used

[endpoints.gpu]
url = "ws://127.0.0.1:9443"         # SSH tunnel to the GPU server
token_env = "LI_ENGINE_TOKEN"

[endpoints.local]
managed = true                      # the client starts and stops this engine
profile = "mac"

[capture]
source = "system"                   # "system" or "app:<application name>"
mic = false

[profiles.mac]
asr = { adapter = "parakeet-mlx", model = "mlx-community/parakeet-tdt-0.6b-v2", step_ms = 1000 }
mt  = { adapter = "openai", base_url = "http://127.0.0.1:11434/v1", model = "<4B-class model>", timeout_ms = 3000 }

[profiles.gpu]
asr = { adapter = "faster-whisper", model = "large-v3", device = "cuda", step_ms = 500 }
mt  = { adapter = "openai", base_url = "http://127.0.0.1:8000/v1", model = "<26B-class model>", timeout_ms = 1500 }
```

## Component boundaries and package layout

```text
live-interpreter/
├── pyproject.toml              one package; extras: client, engine-mlx, engine-cuda, eval, dev
├── src/live_interpreter/
│   ├── protocol/               wire messages and version; pure data, no I/O
│   ├── config.py               TOML schema and loading
│   ├── cli.py                  the `li` command
│   ├── engine/
│   │   ├── server.py           WebSocket endpoint and health check; no model code
│   │   ├── stream.py           one stream: owns its state, wires the pipeline
│   │   ├── ports.py            Transcriber and Translator interfaces
│   │   ├── models.py           loads each model once; serialises inference calls
│   │   ├── pipeline/
│   │   │   ├── vad.py              voice activity detection
│   │   │   ├── local_agreement.py  streaming policy (decode function -> Transcriber)
│   │   │   ├── segmenter.py        sentence, pause and length cuts; committed position
│   │   │   └── translation.py      ordered queue, context, time limit
│   │   └── adapters/
│   │       ├── asr_mlx_whisper.py
│   │       ├── asr_parakeet_mlx.py
│   │       ├── asr_faster_whisper.py
│   │       ├── mt_openai.py
│   │       └── fake.py             deterministic models for tests
│   ├── client/
│   │   ├── audio/              AudioSource interface; tap.py, mic.py, file.py
│   │   ├── link.py             EngineLink: one stream, replay buffer, failover
│   │   ├── endpoints.py        endpoint selection; managed local engine process
│   │   ├── session.py          SessionController: sources -> links -> events -> store and view
│   │   ├── transcript/         model.py, journal.py, export_md.py, export_json.py, history.py
│   │   └── ui/                 captions_model.py (pure), captions_window.py, menu.py
│   └── eval/                   datasets.py, replay.py, metrics.py, report.py
├── native/audiotap/            Swift package: Core Audio tap -> PCM on stdout
├── tests/                      unit/, contract/, e2e/
├── eval/baselines/             committed accuracy and latency baselines per profile
├── docs/                       user and deployment guides
└── openspec/                   specs and changes
```

Dependency rules, checked in CI:

- `protocol` imports nothing from the project.
- `engine` and `client` import `protocol` and `config`, and never each other.
- `engine/adapters/*` import `engine/ports.py`; nothing imports an adapter except the registry in `models.py`.
- `client/ui/*_window.py` and `menu.py` are the only modules that import Qt.
- `client/transcript` knows nothing about audio, engines or the user interface.

Command surface (one `li` command; every user interface action has a command-line equivalent so it can be tested without a window):

| Command | Purpose |
| --- | --- |
| `li app` | Menu bar item and caption window. |
| `li start [--source system\|app:<name>] [--mic] [--title <text>] [--file <path>] [--fast] [--no-ui]` | Run one session in the foreground; an interrupt stops it and finalises the transcript. |
| `li engine --profile <name>` | Run an engine. The client starts this itself for a managed local endpoint. |
| `li sessions`, `li show`, `li open`, `li rename`, `li delete`, `li export` | History and exports. |
| `li setup --profile <name>` | Explicit model download and checks. |
| `li doctor`, `li apps`, `li config show` | Diagnosis, running applications that can be captured, effective configuration. |
| `li eval fetch`, `li eval run`, `li eval check` | Public samples, measurement, comparison with baselines and limits. |

Responsibilities:

| Component | Owns | Does not know about |
| --- | --- | --- |
| `AudioSource` | Device access, resampling, timeline position of frames. | Engines, text. |
| `EngineLink` | One stream to one engine at a time; replay buffer; failover; mapping engine segment numbers to session segment identifiers. | Where audio comes from; what is done with events. |
| `SessionController` | Session life cycle; one link per source; fan-out of events to the store and the view model. | Model details, wire format. |
| Transcript store | Journal, recovery, exports, history. | Everything else. |
| Caption view model | Which lines are visible, partial versus final, status. | Qt, engines. |
| Engine stream | Pipeline state of one stream. | Other streams, the client's session. |
| Model host | Loaded models, inference scheduling. | Streams' text. |

## Backend interface

### Wire protocol, version 1

One WebSocket connection carries one stream.
The health check is a plain HTTP GET on the same port.

Client to engine:

| Message | Form | Content |
| --- | --- | --- |
| `start` | JSON | `protocol` (1), `audio` (`pcm_s16le`, 16000, 1), `source_lang` (`en`), `target_lang` (`vi`), `offset_ms`, `translate` (bool) |
| audio | binary | Raw PCM, any chunk length. The client sends 100 ms chunks. |
| `stop` | JSON | Asks for an orderly stop. |

Engine to client (all JSON):

| Event | Content |
| --- | --- |
| `ready` | `stream` (identifier), `engine` (`version`, `profile`, `asr`, `mt`, `mt_available`) |
| `partial` | `seg`, `start_ms`, `end_ms`, `text`, `stable` (length of the stable prefix) |
| `final` | `seg`, `start_ms`, `end_ms`, `text`, `committed_ms` |
| `translation` | `seg`, and either `text` or `error` |
| `stats` | `received_ms`, `committed_ms`, `lag_ms`, recent recognition and translation times |
| `gap` | `start_ms`, `end_ms`, `reason` |
| `error` | `code`, `message`, `fatal` |
| `closed` | `reason` |

Rules that make the contract useful:

- All times are on the session timeline: `offset_ms` plus the position in the stream's audio, counted in samples.
  The wall clock is never used, so replaying a file faster than real time gives the same timestamps.
- `committed_ms` never decreases.
  Everything before it is either inside a final segment or known to be non-speech.
  This one number is what makes loss-free failover possible: the client only has to keep audio after it.
- The engine keeps no state after `closed`.
  A new connection is a new stream.
- Unknown fields are ignored and unknown event types are skipped, so version 1 can grow without breaking older clients.

### Model ports

The two interfaces inside the engine, shown as shape rather than final code:

```python
class Transcriber(Protocol):
    """Streaming recognition for one stream. One instance per stream."""

    def push(self, audio: FloatArray) -> None:
        """Add speech audio (16 kHz mono) for the open utterance."""

    def poll(self) -> Hypothesis:
        """Return confirmed words (append-only) and tentative words."""

    def end_utterance(self) -> Hypothesis:
        """Voice activity ended: confirm everything and reset."""


class Translator(Protocol):
    async def translate(self, text: str, context: Sequence[SegmentPair]) -> str:
        """Translate one segment. Raises on failure or time limit."""
```

`LocalAgreementTranscriber(decode)` implements `Transcriber` for any batch decoder `decode(audio, prompt) -> list[Word]`.
The MVP adapters are therefore small:

| Adapter | Kind | Used by profile | Content |
| --- | --- | --- | --- |
| `parakeet-mlx` | decode function | `mac` | Calls `parakeet_mlx` and joins subword tokens into timed words. |
| `mlx-whisper` | decode function | - | Calls `mlx_whisper` with word timestamps. |
| `faster-whisper` | decode function | `gpu` | Calls `faster_whisper` on CUDA with word timestamps. |
| `openai` | `Translator` | `mac`, `gpu` | Calls an OpenAI-compatible chat endpoint. |
| `fake` | both | tests | Scripted words and a reversible "translation". |

A natively streaming recognition model would implement `Transcriber` directly and skip `LocalAgreementTranscriber`.

### Inference scheduling

Each model is loaded once per engine process.
Recognition calls from all streams go through one worker per model, first come first served, so the accelerator is never oversubscribed and no stream starves.
Translation calls are asynchronous HTTP requests; the LLM server does its own batching.

## Transcript data model

Storage, one directory per session under `~/Library/Application Support/live-interpreter/sessions/`:

```text
20261219-140502-k3fq/
├── session.json        details of the session; rewritten on stop and on rename
├── journal.jsonl       append-only source of truth; one record per line
├── transcript.json     export, generated from the journal
├── transcript.md       export, generated from the journal
└── metrics.json        latency and reliability numbers; no text
```

Session identifier: local start time plus four random characters, so directories sort by time and never collide.

`session.json`:

| Field | Type | Meaning |
| --- | --- | --- |
| `schema_version` | int | 1 |
| `id` | string | Session identifier. |
| `title` | string | Given by the user, or built from the start time. |
| `started_at`, `ended_at` | ISO 8601 with offset | `ended_at` is null while live. |
| `source_lang`, `target_lang` | string | `en`, `vi` |
| `sources` | list | Captured sources, for example `[{"source": "app", "name": "<application>"}, {"source": "mic"}]`. |
| `engines` | list | `{from_ms, endpoint, profile, asr, mt}` for each engine used, in order. |
| `recovered` | bool | True when finalised after a crash. |

Journal records (`journal.jsonl`), each with a type field `t`:

| `t` | Fields | Written when |
| --- | --- | --- |
| `segment` | `id`, `source`, `start_ms`, `end_ms`, `text` | A final event arrives. |
| `translation` | `id`, `text` or `error` | A translation event arrives. |
| `gap` | `source`, `start_ms`, `end_ms`, `reason` | Audio was lost or dropped. |
| `engine` | `from_ms`, `endpoint`, `profile`, `asr`, `mt` | An engine starts to be used. |

Segment identifiers are assigned by the client and increase over the whole session, across sources and across failovers.
Each record is flushed to disk when written.
Recovery reads the journal and ignores a torn last line.

`transcript.json`:

```json
{
  "schema_version": 1,
  "session": { "id": "20261219-140502-k3fq", "title": "...", "started_at": "...", "ended_at": "...", "source_lang": "en", "target_lang": "vi", "sources": [], "engines": [], "recovered": false },
  "segments": [
    { "id": 1, "source": "system", "start_ms": 4210, "end_ms": 7830, "text": "Good morning, can everyone hear me?", "translation": "Chào buổi sáng, mọi người có nghe rõ tôi không?" },
    { "id": 2, "source": "mic", "start_ms": 8400, "end_ms": 9650, "text": "Yes, loud and clear.", "translation": null, "translation_error": "timeout" }
  ],
  "gaps": [ { "source": "system", "start_ms": 600000, "end_ms": 615000, "reason": "engine_unavailable" } ]
}
```

`transcript.md`:

```markdown
# Session 2026-12-19 14:05

- Date: 2026-12-19 14:05 (+07:00)
- Duration: 58 min
- Languages: en -> vi
- Sources: system, mic

## Transcript

**[00:00:04] System**
Good morning, can everyone hear me?
> Chào buổi sáng, mọi người có nghe rõ tôi không?

**[00:00:08] Mic (me)**
Yes, loud and clear.
> (not translated)

_[00:10:00] Gap of 15 s on system: engine unavailable._
```

A session that ends with no segment is deleted.
Exports are a pure function of `session.json` and `journal.jsonl`, so they can be regenerated at any time.

## Latency budget

The numbers below are engineering targets derived from the pipeline structure and published speed figures for these models.
They are not measurements.
Task group 11 measures them on the reference hardware and either confirms the limits in the specs or proposes a spec change with the measured values.

Reference hardware: one H100 (80 GB) for the `gpu` profile; the development Mac (Apple Silicon, 16 GB or more) for the `mac` profile, with its exact model recorded in each evaluation report.

| Stage | `gpu` profile | `mac` profile | Note |
| --- | --- | --- | --- |
| Capture chunk | 100 ms | 100 ms | Frame size of the sources. |
| Network | 20 to 50 ms | under 5 ms | Tunnel or private network; loopback. |
| Wait for next decode step | 250 ms average | 500 ms average | Half of `step_ms` (500 and 1000). |
| Decode of the open window | 100 to 200 ms | 300 to 600 ms | Window is at most 15 s. |
| Tentative text visible | about 0.5 s | about 1.2 s | After the word was spoken. |
| Confirmation by a second decode | plus 500 ms | plus 1000 ms | LocalAgreement needs two agreeing decodes. |
| Segment close | 0 to 600 ms | 0 to 600 ms | Sentence end is immediate; pause detection waits 600 ms. |
| Final event after end of speech | about 0.8 s | about 1.8 s | Spec limit: 1.0 s and 2.0 s median. |
| Translation of one segment | 200 to 400 ms | 800 to 1400 ms | About 25 output tokens. |
| Vietnamese caption after end of speech | about 1.2 s | about 3.0 s | Spec limit: 1.5 s and 3.5 s median. |

Levers if the budget is missed, in the order to try them:

1. Shorter `step_ms` (more decodes, more compute).
2. A faster recognition model on the GPU (large-v3-turbo instead of large-v3).
3. A smaller translation model; the words are already shown as the model produces them.
4. A natively streaming recognition model behind the `Transcriber` port.

## Failure modes

| Failure | Detection | Response | User sees |
| --- | --- | --- | --- |
| GPU server unreachable at start | Health check gets no answer in 3 s. | Use the next endpoint; start the managed local engine if needed. | Status names the endpoint in use. |
| GPU server lost during a session | Connection closes, or nothing received for 10 s (the engine sends `stats` every 5 s). | Open a stream on the next endpoint with `offset_ms` set to the last `committed_ms`; replay the buffered audio after that position. | "Reconnecting", then live on the fallback; no missing sentence. |
| No engine available | All endpoints fail. | Keep capturing into the replay buffer (60 s); retry endpoints with backoff; when the buffer overflows, drop the oldest audio and journal a gap. | "Captions interrupted"; the session stays open. |
| Local engine crashes | Child process exits. | Restart it (at most three times in a row), then replay as above. | Short pause in captions. |
| Engine slower than real time | `lag_ms` in `stats` grows. | Engine sends fewer partials first; finals stay complete. The client shows the lag in its status. | Captions late; nothing is lost. |
| Engine must shed audio | Input buffer over 120 s. | Engine drops the oldest audio and sends `gap`; the client journals it. | Gap line in the transcript. |
| Translation model down or slow | Time limit or HTTP error in the adapter. | `translation` event with `error`; recognition continues; the next segment is tried normally. | English caption marked as not translated. |
| Capture helper dies or device changes | Helper exits or reports a device change. | Restart the helper; new stream offset from the session clock; journal a gap for the lost range. | Usually nothing; a gap of a second or two. |
| Permission missing | Helper reports the error, or only silence for 30 s. | Refuse to report live; show which permission to grant. | Clear message with the settings location. |
| Client crash or forced quit | Next start finds a session without `ended_at`. | Rebuild from the journal, mark as recovered, write exports. | Recovered session in the history. |
| Disk full or not writable | Journal write fails. | Keep captions running; show an error; retry writes. | Error status; captions continue. |
| Very long session | None needed. | Bounded audio window, bounded context, bounded replay buffer, append-only journal. | Same behaviour in hour three as in minute one. |

The replay buffer is the only mechanism behind most of this table.
The link keeps every frame after the last `committed_ms`, up to 60 seconds.
It serves as the send queue when the network is slow, as the replay source after a failover, and as the holding area while the local engine starts.

Starting the local engine cold after a failure takes several seconds (model load).
The buffered audio is then processed faster than real time until captions catch up.
Keeping a warm standby engine is listed under "Later, if needed".

After a failover the client stays on the fallback for the rest of the session.
Switching back in the middle of a session risks flapping and brings little; the next session starts from the preferred endpoint again.

## Privacy and security

- **Data flow**: audio goes from the capture helper to the client, to the configured engine, and nowhere else.
  Text goes from the engine to the client and into the session directory.
  The engine sends segment text to its own LLM server on the same machine.
- **No third parties**: no cloud speech or translation API is called.
  Models are downloaded only by explicit setup commands, and a session works with no internet access once they are present.
- **No audio at rest**: there is no code path that writes audio to disk, on either side.
  Audio lives in bounded memory buffers (15 s window in the engine, 60 s replay buffer in the client).
- **Engine statelessness**: the engine holds a stream's audio and text only while the stream is open.
- **Network exposure**: the engine binds to the loopback address by default.
  The GPU server is reached through `ssh -L`, so the engine stays on loopback there too.
  Binding to another address requires a token, and the engine refuses to start without one.
  TLS termination, if ever needed, belongs to a reverse proxy.
- **Logs**: structured logs carry identifiers, timings and counts, never text.
  A debug flag that logs text exists for development and prints a warning when on.
- **Repository hygiene**: `.gitignore` excludes audio formats, session data and model caches.
  A CI check fails on any tracked audio file or session directory.
  Tests use synthetic text and public datasets fetched by script.
- **No telemetry**: the product sends nothing about its use to anyone.
- **Not covered**: encryption of transcripts at rest (the user's disk encryption applies) and hiding the caption window from screen sharing.

## Observability

- **Engine logs**: JSON lines with stream identifier, event, and durations.
  One summary line per stream at close: audio seconds, speech seconds, segments, real-time factor, recognition and translation time percentiles, failed translations, gaps.
- **Health check**: state (`loading` or `ready`), version, profile, models, translation availability, open streams.
- **`stats` events**: every 5 seconds per stream; also serve as the liveness signal for failover.
- **Client status**: endpoint in use, live or reconnecting or interrupted, shown in the caption window and the menu.
- **`metrics.json` per session**: latency percentiles (first partial, final, translation, caption shown), failovers, gaps, dropped frames, engines used.
  It contains no text, so it can be shared when reporting a problem.
- **`li doctor`**: checks permissions, the capture helper, each endpoint's health, the LLM server and the presence of models, and prints what to fix.
- **Evaluation reports**: accuracy and latency per profile, saved as JSON with the hardware and model names, and compared with committed baselines.

## Test strategy

| Level | What it covers | Models | Runs |
| --- | --- | --- | --- |
| Unit | Protocol encoding, LocalAgreement with a scripted decoder, segmenter cuts, committed position, replay buffer, failover state machine with a fake clock, journal recovery, exporters against golden files, caption view model. | None | CI, every push |
| Contract | The stream protocol over a real WebSocket: ordering, stop, errors, isolation, health, token. The target engine is a parameter, so the same suite runs against a fake-model engine, the `mac` profile and the `gpu` profile. | Fake in CI; real on demand | CI with fakes; by hand on Mac and GPU server |
| End to end | File source through client and engine to transcript files, with fake models. Failure injection: kill the engine in mid-sentence, stall the socket, stop the LLM server. | Fake | CI |
| Evaluation | Accuracy and latency on public audio at real-time pace, compared with baselines. | Real | By hand and before releases, on the reference hardware |
| Soak | A 3 hour synthetic stream: flat latency, flat memory, intact journal. | Real | Before releases |
| Manual | Capture permissions, caption window above full-screen applications, a real call and a real video using public material. | Real | Checklist in `docs/` |

Evaluation data, all public and fetched by script with checksums, never committed:

- **FLEURS, English test split** (CC BY 4.0): read English speech with reference transcripts, aligned by sentence with Vietnamese reference translations.
  It gives word error rate and chrF from one data set, and is the "public evaluation set" the specs refer to.
- **AMI Meeting Corpus excerpt** (CC BY 4.0): real meeting audio with several speakers, for a word error rate check on conversational speech.
  Tracked in reports but not gated at first.
- **Synthetic long stream**: FLEURS utterances joined with random pauses and music-only stretches, for the soak test and the non-speech requirement.

Golden files come in two kinds.
Deterministic ones (fake models, exporters) are compared exactly.
Real-model outputs are not compared exactly, because they change with model and hardware; they are held to thresholds: word error rate and chrF against the references, plus "no worse than the committed baseline by more than one point".

Latency is measured from the protocol alone.
The replay tool knows the audio time of every chunk it sends and the arrival time of every event, so first-partial, final and translation latency need no instrumentation inside the engine.
Caption latency adds a timestamp taken when the view model shows the line.

## Rollout plan

There is nothing to migrate.
The work lands in small phases, each one usable or testable on its own, in the order of `tasks.md`:

| Phase | Result | Task groups |
| --- | --- | --- |
| 0. Skeleton | Repository builds, lints, tests; privacy checks in CI. | 1 |
| 1. Contract first | Protocol, engine with fake models, contract suite, client link, file source: a headless end-to-end run that prints captions. | 2, 3, 4 |
| 2. Transcript | Sessions are saved, exported, recovered, listed. | 5 |
| 3. Real models on the Mac | Streaming recognition and translation with the `mac` profile; first accuracy numbers. | 6, 7 |
| 4. Live use | System, application and microphone capture; caption window and menu. First version usable for real sessions, local only. | 8, 9 |
| 5. GPU server and failover | `gpu` profile, deployment guide, endpoint order, loss-free fallback. | 10 |
| 6. Proof | Latency and soak measurements against the spec limits, baselines committed, user guide. | 11 |

Rollback is by phase: every phase is a set of small pull requests, and until phase 4 nothing is user-facing.
From phase 5 on, removing the GPU endpoint from the configuration returns the product to the local-only behaviour of phase 4.

## Risks / Trade-offs

- [LocalAgreement adds one decode step of delay before text is confirmed] → Tentative text is shown immediately as partial; only confirmation waits.
  The step is configurable per profile, and a natively streaming model can replace the policy behind the same port.
- [The latency limits in the specs are targets, not measurements] → Task group 11 measures them.
  If a limit cannot be met with the levers listed under "Latency budget", the spec is changed through a normal OpenSpec change with the measured numbers.
- [The local Mac may be too slow or too small for a large Whisper model plus an LLM at the same time] → The `mac` profile is configuration: a smaller translation model or `step_ms` of 1500 keeps it usable.
  `li doctor` reports memory pressure and lag.
- [Whisper invents text on music and noise, which is common in videos] → Voice activity detection gates decoding, a phrase filter and a confidence check drop the rest, and the evaluation includes music-only stretches.
- [Translation by clause can read less naturally than by full sentence] → Cuts prefer sentence ends, the hard limit is 15 s, and the previous segments are given as context.
- [An LLM can add or drop content] → Temperature 0, a strict prompt, an output length cap relative to the input, and a chrF gate in evaluation.
- [Microphone picks up the speakers and duplicates playback text] → The microphone is off by default and the guide recommends headphones when it is on.
  Echo cancellation in the helper is listed under "Later, if needed".
- [Application-only capture depends on finding all processes of an application, and browsers play audio from helper processes] → The helper resolves processes by application identifier including helpers and re-resolves when processes appear.
  System audio stays the default and the fallback.
- [macOS attributes the audio permission to the terminal that started the client, which confuses users] → `li doctor` explains it.
  A signed application bundle is the real fix and is listed under "Later, if needed".
- [Two processes on the Mac instead of one] → Accepted for the single code path.
  The client owns the child's life cycle and the contract suite covers it.
- [A shared token over an SSH tunnel is basic security] → Enough for one user and one server on loopback.
  Anything multi-user needs real authentication, which is out of scope.
- [Whisper and Gemma model terms differ from the code licence] → Models are downloaded by the user, never redistributed in the repository, and their licences are listed in the documentation.

## Later, if needed

None of this is in the MVP.
Each item names the seam where it would attach, to show that the design does not block it.

| Option | Trigger | Where it attaches |
| --- | --- | --- |
| Natively streaming recognition model | Latency limits missed, or a clearly better model appears. | New `Transcriber` adapter. |
| Warm standby local engine | Cold fallback gap is annoying in practice. | `endpoints.py` starts the managed engine at session start. |
| Automatic return to the preferred endpoint | Long sessions on a flaky network. | Failover state machine in `link.py`. |
| Text-only translation request and `li retranslate` | Many segments left untranslated after outages. | New HTTP route on the engine; store already keeps the journal. |
| Glossary of terms and names | Recurring domain terms translated inconsistently. | Translator prompt; configuration. |
| Echo cancellation for the microphone | Microphone used without headphones. | `audiotap` helper. |
| Speaker diarization | Need to know who said what in meetings. | New pipeline stage; optional `speaker` field on segments. |
| Other language pairs | A second target language is wanted. | `start` already carries the languages; profiles list what they offer. |
| Batched decoding across streams, more GPUs | Many concurrent users on one server. | `models.py` scheduler; engines behind a load balancer. |
| Real authentication and TLS | Engine exposed beyond one user's tunnel. | Reverse proxy in front of the engine. |
| Opus audio on the wire | Engine reached over a slow link. | `audio` field of `start`. |
| SQLite index and search | Hundreds of sessions. | `history.py`; journal stays the source of truth. |
| Signed macOS application bundle | Users other than the developer. | Packaging only. |
| Native Swift or browser client | Better Mac experience or other platforms. | Speaks stream protocol v1; engine unchanged. |
| Prometheus metrics and tracing | An operated, shared GPU service. | Engine health and stats already expose the numbers. |

## Open Questions

These can be answered during implementation without changing the specs, the approach or the task breakdown.

- **Code licence**: task 1.1 adds the MIT licence unless the owner names another one.
  Changing it later touches only the `LICENSE` file and `pyproject.toml`.
- **Default model names**: the exact recognition and translation model tags per profile are set by the first evaluation runs (tasks 6.6, 7.4 and 10.5).
- **Reference Mac**: the exact Mac model used for the `mac` profile limits is recorded with the first baseline (task 6.6).
- **Command name**: `li` is assumed as the short command.
  If it clashes with something on the owner's machine, only `pyproject.toml` and the documentation change.
