# live-interpreter

Realtime English to Vietnamese interpreter for anything you listen to on your Mac.

Turn it on during a Zoom, Google Meet or Teams meeting, a YouTube video, a recorded talk or a livestream.
It shows what is said in English with the Vietnamese meaning, and saves a transcript of the whole session, both languages side by side.

There are two ways to use it:

- **The live app**, `li app`, is for calls in English.
  It shows the client's words with their meaning in Vietnamese, and suggests all the time what you could say next.
  The Mac recognises the speech; the text goes to Anthropic for the translation and the suggestions, after you agreed to it in the app.
- **The terminal**, `li start`, prints Vietnamese captions for anything that plays on the Mac.
  Recognition and translation run on your own machines: on the Mac itself (Apple Silicon) or on your own GPU server.
  It falls back to the local engine when the server is not reachable.

## Quick start

The live app needs a Mac with Apple Silicon, macOS 26 or newer, [uv](https://docs.astral.sh/uv/), the Swift toolchain of Xcode or the Command Line Tools, and the `omp` command with a login for Anthropic:

```bash
git clone https://github.com/Huy-Hieuu/live-interpreter.git
cd live-interpreter
uv sync --extra client
uv run li app                              # builds, installs and opens the app
```

Captions in the terminal need macOS 14.2 or newer and local models:

```bash
uv sync --extra client --extra engine-mlx
native/audiotap/build.sh
brew install ollama && ollama serve        # in its own terminal
uv run li setup --profile mac              # downloads the models once
uv run li start                            # captions for everything the Mac plays; Ctrl-C stops
```

The [user guide](docs/user-guide.md) walks through a first call with the app and a first session in the terminal, and shows where transcripts are stored.
To run the models on your own GPU server, see [setup-gpu.md](docs/setup-gpu.md).

## Status

The MVP is implemented as one OpenSpec change, following its task list, and the live app as another one.
What still needs checking by hand on a Mac and on a GPU server is listed in [docs/acceptance.md](docs/acceptance.md).

## What the MVP does

- Captures the audio playing on the Mac without a virtual audio driver: all system audio or one chosen application, plus the microphone if you switch it on.
- Recognises English speech as a stream and translates each sentence to Vietnamese.
- Prints the English text and its translation in the terminal while the session runs.
- Saves one transcript per session as Markdown and JSON, with timestamps, the English original, the Vietnamese translation and the audio source of each segment.
- Keeps a history of past sessions that you can list, open, rename and delete.
- Runs the models locally or on a GPU server, chosen in one configuration file.

## Architecture in short

```mermaid
flowchart LR
    audio["Audio on the Mac<br/>system, one app, mic"] --> client["Client<br/>capture, captions, transcript"]
    client <-->|"one streaming protocol"| engine["Engine<br/>speech recognition and translation"]
    engine -.runs on.-> mac["Mac, Apple Silicon"]
    engine -.or on.-> gpu["GPU server"]
    client --> files["Transcript<br/>Markdown and JSON"]
    call["Call on the Mac<br/>client's sound, mic"] --> app["Live app<br/>window, speech recognition of macOS"]
    app <--> brain["Brain, part of the client<br/>turns, suggestions, transcript"]
    brain <-->|"text only"| cloud["Anthropic<br/>translation and suggestions"]
    brain --> files
```

The live app is a small macOS program with one page, and the brain is a Python process that it starts and ends.
It needs no engine.
For `li start`, the client contains no model code, and the engine is the same program on the Mac and on the GPU server.
On the Mac the engine recognises speech with NVIDIA Parakeet on MLX and translates with Gemma 4 E2B in Ollama; the GPU server uses Whisper large-v3 and a larger Gemma 4 model in vLLM.
The full design, with alternatives, trade-offs, data model, latency budget, failure modes and test strategy, is in [`design.md`](openspec/changes/add-mvp-live-interpreter/design.md).

## Privacy

- The live app recognises speech on the Mac, and no sound leaves it.
  The text of the call and the chosen notes are sent to Anthropic for the translation and the suggestions.
  The app says so before the first call and listens only after you agreed.
- `li start` sends session audio only to the engine you configured, never to a third party.
  It sends session text only to that engine and to the model servers you configured.
  With the default configuration everything stays on your Mac.
- The copilot of `li start --copilot` can use a cloud provider, and it is off by default.
  Before its first use you agree to the provider with `li copilot check`.
  With a local model the text stays on your Mac.
- Audio is never written to disk.
- This repository must never contain recordings, transcripts of real sessions or names from them.
  Tests use synthetic data and public data sets only.
- `scripts/check_privacy.py` checks these points on a running system: the network destinations of a session and any audio file it created.

## How the specs are organised

This project uses [OpenSpec](https://github.com/Fission-AI/OpenSpec) for spec-driven development: the behaviour is agreed in writing before code is written.

```text
openspec/
├── config.yaml                        project context and rules for spec work
├── specs/                             current truth: what the product does (empty until the first change is archived)
└── changes/
    ├── add-live-app/                  the app for live calls, in progress
    ├── add-meeting-copilot/           suggestions, recap and notes for meetings, in progress
    ├── add-mvp-live-interpreter/      the MVP, in progress
    │   ├── proposal.md                why, what changes, which capabilities
    │   ├── design.md                  how: architecture, decisions, trade-offs
    │   ├── tasks.md                   ordered, pull-request-sized implementation steps
    │   └── specs/<capability>/spec.md requirements and scenarios per capability
    └── archive/                       finished changes
```

A change is a proposal to add or modify behaviour.
When its tasks are done and accepted, it is archived and its spec deltas become the main specs under `openspec/specs/`.

The MVP change defines nine capabilities:

| Capability | What it covers |
| --- | --- |
| `audio-capture` | System audio, application audio and optional microphone, without a virtual driver. |
| `interpretation-stream` | The one streaming contract between client and engine. |
| `speech-recognition` | Streaming English recognition: partial and final segments, latency, accuracy. |
| `translation` | English to Vietnamese translation of final segments, with context. |
| `backend-selection` | Local Mac or GPU server by configuration, and fallback without losing speech. |
| `live-captions` | Captions in the terminal and the status display. |
| `session-transcript` | The transcript data model, crash-safe saving, Markdown and JSON export. |
| `session-history` | Listing, opening, renaming and deleting past sessions. |
| `data-privacy` | Where audio and text may go, and what is never stored or logged. |

The change `add-meeting-copilot` adds the suggestions for what to say next, and the recap after the call with decisions, promises and a draft message.
Its [proposal](openspec/changes/add-meeting-copilot/proposal.md) explains what it does and how it affects privacy.
The change `add-live-app` puts both into one app for live calls and removes the earlier caption window; see its [proposal](openspec/changes/add-live-app/proposal.md) and [the user guide](docs/user-guide.md#2-a-call-with-the-live-app).

Suggested reading order: `proposal.md`, then `design.md`, then the specs, then `tasks.md`.

## Working with the specs

Install the OpenSpec command-line tool (Node.js 22.20 or newer) and switch its telemetry off:

```bash
npm install -g @fission-ai/openspec@latest
openspec config set telemetry.enabled false
```

Useful commands, run from the repository root:

```bash
openspec list                                        # changes in progress
openspec show add-mvp-live-interpreter               # one change with its spec deltas
openspec validate add-mvp-live-interpreter --strict  # check the format
openspec list --specs                                # main specs, after the first archive
```

The OpenSpec workflow skills for coding agents are committed in `.agents/skills/` and work with Claude Code, Codex and Oh My Pi.
An agent proposes a change with `openspec-propose`, implements it with `openspec-apply-change` and archives it with `openspec-archive-change`.

## Contributing

- Behaviour changes start as an OpenSpec change, not as code.
- Implement the tasks of a change in order, one pull request per task, each with its acceptance check.
- Never commit audio files, session data or credentials.
