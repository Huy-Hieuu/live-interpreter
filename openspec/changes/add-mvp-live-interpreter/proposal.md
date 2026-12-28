# Proposal: MVP live interpreter

## Why

A Vietnamese speaker who listens to spoken English on a computer has to follow it unaided, whether it is an online meeting (Zoom, Google Meet, Microsoft Teams), a YouTube video, a recorded talk or a livestream.
Built-in captions are tied to one application, often do not translate to Vietnamese well, send audio to third-party clouds, and leave the user with no bilingual record they own.

This change defines the first usable version of live-interpreter: turn it on, and any English speech playing on the computer is shown as live Vietnamese captions and saved as a transcript (English original and Vietnamese translation).
Meetings are one use case among several; the unit of work is a session, which is one run of the interpreter from start to stop.
The repository is empty today, so this change also fixes the architecture, the stack and the module boundaries that later changes build on.

## What Changes

- Capture the audio playing on a Mac without a virtual audio driver: all system audio, or the audio of one chosen application, and optionally the microphone.
- Recognise English speech as a stream: unstable partial text within about a second, then stable final segments with timestamps.
- Translate each final segment to Vietnamese, using a little preceding context so sentences stay coherent.
- Print the English original and the Vietnamese translation in the terminal while the session runs.
  A caption window came first; the change `add-live-app` removed it.
- Save one transcript per session as Markdown and JSON: timestamps, English original, Vietnamese translation, and the audio source of each segment (`system`, `app` or `mic`), which also tells the user's own speech apart from everything else.
- Keep a session history: list, open, rename and delete past sessions.
- Run speech recognition and translation in one "engine" that works both on an Apple Silicon Mac and on an NVIDIA GPU server.
  The same client talks to either one through the same streaming contract; which one is used is a configuration choice.
- Fall back automatically from the GPU server to the local engine when the server is unreachable or fails during a session, without losing speech.
- Keep audio and transcripts on machines the user controls, and never store audio.
- Provide a repeatable evaluation harness (public sample audio, accuracy and latency measurement) so changes to models or code can be checked.

Out of scope for this change (see `design.md` for the full list of non-goals):

- Other language pairs, and translating the user's speech back into English.
- Spoken output (text to speech) or a virtual microphone.
- Telling apart individual speakers within one audio source (diarization).
- Summaries, action items and search across sessions.
- Windows and Linux clients, browser extensions and mobile apps.
- Multi-user accounts, a hosted service and bot participants that join a call.

## Capabilities

### New Capabilities

- `audio-capture`: capturing system audio, the audio of one application, and optional microphone audio, and delivering it as labelled audio streams.
- `interpretation-stream`: the streaming contract between the client and an interpretation engine (audio in; partial, final and translated segments out), including engine health and stream statistics.
- `speech-recognition`: turning streamed English speech into partial and final text segments with timestamps, within stated latency and accuracy limits.
- `translation`: translating final English segments into Vietnamese, with context, within stated latency limits, and degrading cleanly when translation is unavailable.
- `backend-selection`: choosing by configuration where the engine runs (local Mac or GPU server) and falling back to another engine without losing speech.
- `live-captions`: the captions in the terminal, the session start and stop controls, and the status display.
- `session-transcript`: the per-session transcript data model, crash-safe saving, and export to Markdown and JSON.
- `session-history`: listing, opening, renaming and deleting saved sessions.
- `data-privacy`: where session audio and text are allowed to go, what is never stored or logged, and how the repository is kept free of private data.

### Modified Capabilities

None.
There are no existing specs.

## Impact

- **Code**: new Python package `live_interpreter` (client, engine and shared protocol), a small Swift command-line helper for macOS audio capture, tests and an evaluation harness.
  No code is written in this change; `tasks.md` is the implementation plan.
- **Dependencies**: Python 3.12 with MLX-based Whisper on Apple Silicon and CTranslate2-based Whisper on CUDA, a voice activity detector, an OpenAI-compatible LLM server for translation (for example Ollama locally and vLLM on the GPU server), and a WebSocket library.
  Exact picks and their reasons are in `design.md`.
- **Systems**: an Apple Silicon Mac running macOS 14.2 or newer (client and local engine) and, optionally, a Linux GPU server reachable over a private network or an SSH tunnel.
- **Permissions**: macOS "System Audio Recording" and, only when the microphone is used, "Microphone".
- **Data**: transcripts are written to a per-user data directory outside the repository.
  Audio is never written to disk.
- **Repository**: adds OpenSpec (`openspec/`), agent workflow skills (`.agents/skills/`, `.claude/skills/`), a privacy-oriented `.gitignore`, and an updated `README.md`.
