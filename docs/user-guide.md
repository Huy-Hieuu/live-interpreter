# User guide

This guide takes you from a fresh checkout to live Vietnamese captions on your Mac, with the engine running on the Mac itself.
To run the engine on a GPU server instead, see [setup-gpu.md](setup-gpu.md) after this guide.

## 1. Install

You need a Mac with Apple Silicon, macOS 14.2 or newer, 16 GB of memory and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Huy-Hieuu/live-interpreter.git
cd live-interpreter
uv sync --extra client --extra engine-mlx
native/audiotap/build.sh
```

The last command builds `audiotap`, the small helper that captures the audio the Mac plays.
It needs the Swift toolchain of Xcode or the Command Line Tools.

## 2. Set up the models

Translation runs in Ollama next to the engine.
Install it, start it and download the models once:

```bash
brew install ollama
ollama serve
uv run li setup --profile mac
uv run li doctor
```

Run `ollama serve` in its own terminal, or install the Ollama app instead, which starts the server at login.
`li setup` is the only step that downloads anything; afterwards, sessions work without internet.
`li doctor` prints `ok` or `FAIL` for each part, with the fix for every failure.
[setup-mac.md](setup-mac.md) explains each step and the typical problems.

## 3. A first session on a video

Start the menu bar app:

```bash
uv run li app
```

A "Li" item appears in the menu bar.
Open a video with English speech, for example a talk on YouTube, and play it.
In the menu, choose Source > System audio, or the browser that plays the video, then Start session.

The first start asks for System Audio Recording permission for your terminal application; allow it.
If you denied it before, [permissions.md](permissions.md) shows where to switch it on.

The caption window appears at the bottom of the screen with the Vietnamese translation of each sentence, a moment after it is spoken; the words appear as they are translated.
The newest sentence is always in view; older ones glide up when it needs the room, so make the window taller to keep more of them.
The window stays above other windows, also above a video in full screen, and never takes the keyboard from the application you are using.

- Drag the window to move it, and drag its bottom-right corner to resize it.
- Right-click it for larger or smaller text, a more or less transparent background, and Show original, which adds the English text and the words being recognised.
- The line at the bottom is the status: `live on local` while captions run, `reconnecting` or `captions interrupted` while the engine is not reachable.

Choose Stop session in the menu to end the session.
A notification shows where the transcript was saved, and Open last transcript in the menu opens it.

Without the menu bar, the same session runs from the terminal and stops with Ctrl-C:

```bash
uv run li start
uv run li start --source "app:Google Chrome"
uv run li apps
```

`li apps` lists the applications whose audio can be captured on their own.
Add `--no-ui` to print the captions in the terminal instead of the caption window.

## 4. A session on a meeting

In a meeting, you also want your own voice in the transcript.
Switch on Microphone in the menu before Start session, or start from the terminal with:

```bash
uv run li start --source "app:zoom.us" --mic
```

The first session with the microphone asks for Microphone permission; allow it.

Wear headphones.
With speakers, the microphone also picks up the other people, and their words end up in the transcript twice.

Your own words are saved in the transcript with the source `mic`, but they are not shown in the caption window, which is for the other people.
Set `show_mic = true` under `[captions]` in the configuration to show them too.

## 5. Interpreting a recording

A recorded meeting or talk can be interpreted from its audio file, in real time:

```bash
uv run li start --file talk.wav
```

`li` reads WAV, FLAC and other formats that `soundfile` supports, at any sample rate.

## 6. Where transcripts are stored

Every session is saved in its own directory under `~/Library/Application Support/live-interpreter/sessions/`, with the transcript as Markdown (`transcript.md`) and JSON (`transcript.json`).
A session is saved while it runs, so a crash or a power cut does not lose it.
Audio is never saved.
[transcript-format.md](transcript-format.md) describes the files, and `client.data_dir` in the [configuration](configuration.md) moves them.

Past sessions are listed in Recent sessions in the menu, or in the terminal:

```bash
uv run li sessions
uv run li show <id>
uv run li open <id>
uv run li rename <id> "Weekly sync"
uv run li export <id>
uv run li delete <id>
```

`li sessions` prints each session's identifier, start time, length and title.
`li open` opens the Markdown transcript in your default application, and `li delete` asks before it removes a session and all its files.

## 7. Settings

All settings live in one file, `~/.config/live-interpreter/config.toml`, which is optional.
Print the settings in effect with:

```bash
uv run li config show
```

[configuration.md](configuration.md) lists every setting: the caption lines, the default source, the microphone, the engines to use and their order.
