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

Say a few words at the start and look at the status line of the caption window: it has to change to "microphone hears you".
Until then it shows the level of the input.
A warning in amber appears within 5 seconds when the microphone gives no signal, only silence, or a very weak signal, also in the middle of a call.
The captions of the other side go on in any case.
When you connect a headset during the call, the session continues with its microphone.

Wear headphones.
With speakers, the microphone also picks up the other people, and their words end up in the transcript twice.

Your own words are saved in the transcript with the source `mic`, but they are not shown in the caption window, which is for the other people.
Set `show_mic = true` under `[captions]` in the configuration to show them too.

## 5. The meeting copilot

The copilot suggests one or two short English sentences you can say when somebody asks you something, asks for something risky, or got something wrong.
The rest of the time it stays silent.
It is off by default.

**Choose a model.**
The built-in setting uses the local Ollama model: nothing leaves the Mac, but it misses about four of ten moments.
A cloud model finds nearly all of them; [configuration.md](configuration.md) shows how to add one.
Then check it:

```bash
uv run li copilot check
```

This names who receives the text of your calls, asks for your agreement, and times one invented question.

**Write notes.**
Use one folder per person or project:

```bash
uv run li context new bike-shop
```

This creates `notes.md` in `~/Library/Application Support/live-interpreter/contexts/bike-shop/`; "Open the folder with all notes" in the menu brings you there.
Fill it with short facts: who they are, what was agreed, prices, dates, what is not included.
You can put Word files (`.docx`), PDF files, and other Markdown and text files beside it, for example the offer you sent.
The copilot takes its facts from these notes and from the call.
Everything under a heading with the word "private" guides it but is never said, and the figures there never leave the Mac:

```markdown
# Bike shop
Me: Minh (Min, Ming)
Others: Karen (owner), Tom
First version: product list and repair calendar, 6 weeks, 9500 dollars.
Not included: card payment.

## Limits (private)
Lowest price 8800 dollars.
```

The `Me:` line is your name, with the ways speech recognition may write it in brackets.
`Others:` lists the other people in the call.
With two or more of them, the copilot stays silent while they talk to each other: it waits until your name is called or you have just spoken.

List names and terms that speech recognition gets wrong, with what it writes instead in brackets:

```markdown
## Terms
Kubernetes, Argo CD (our go see dee), Kafka (cough car)
```

The copilot corrects what is in brackets, and long terms also without brackets.
Captions and transcript keep what was recognised.

A single line that begins with `(private)` is private as well.
In a PDF nobody can see where a private part ends, so everything after the word is private.

Then check what the copilot can use:

```bash
uv run li context check bike-shop
```

It shows each file with its size and its private part, and names files that cannot be read or do not fit into the limit of 24,000 characters.
A scanned PDF contains pictures and no text, so it is named too.
Files are used in the order of their names.

**Start.**
In the menu, choose Meeting copilot, choose the folder under Notes for the copilot, then Start session.
From the terminal:

```bash
uv run li start --copilot bike-shop
```

The microphone is always on with the copilot, so that it knows when you answer.
Say a few words first: the status line has to change to "microphone hears you".
Wear headphones.
The status line shows during the whole session who receives the text.

A suggestion appears above the captions and leaves when you have answered or the talk has moved on.
A blue edge is an answer to a question; an amber edge warns you about a risk or a misunderstanding.
Click it to remove it.

![A suggestion with a blue edge above the captions, with its meaning in Vietnamese below](images/copilot-question.png)

| Keys | What they do |
| --- | --- |
| Control Option H | Help me now. Again while it is visible: shorter, ask back, decline politely. |
| Control Option W | What did they just ask? Shows the last question in English and Vietnamese. |
| Control Option E | Say this in English: type Vietnamese, press Enter. Esc closes the field. |
| Control Option X | Dismiss the suggestion. |

The keys work in every application, and the menu has the same entries.
Change them under `[hotkeys]` in the configuration.

The model sometimes gives no words, or declines; the status line then says so.
A suggestion can be wrong, so say only what you know is true.

**After the call.**
When you stop the session, the transcript is saved first, and then the same model writes the recap: summary, decisions, what each side promised, open questions, and a draft message to the other side.
With a cloud model this takes a few seconds; a model on this Mac needs up to a minute for every ten minutes of talk, and it misses more than it finds.
The notification opens the recap, and the menu has "Open last recap" and "Copy draft message".
From the terminal:

```bash
uv run li recap <id>
uv run li recap <id> --message
```

Under each point you see when it was said and the words themselves.
A point that the transcript does not support is left out, and the recap says how many there were.
`li` never sends the message; read it first.
`--again` writes a recap anew, and a session without the copilot can get one this way too.

**When something is wrong.**

| You see | What it means | What to do |
| --- | --- | --- |
| "microphone is silent" in amber | No sound at all arrives, so the copilot cannot know when you answer. | Look for a mute switch, then check the input in System Settings, Sound. |
| "microphone has not heard you yet" | There is sound, but none of your words so far. | Say a few words; choose the microphone you speak into as the input. |
| "copilot not available" | The model did not answer. | Captions go on. Check the network, or start Ollama, and run `uv run li copilot check` after the call. |
| "the notes are too long for" a model | Ollama reads only a part of them. | Start Ollama with `OLLAMA_CONTEXT_LENGTH=16384`, or shorten the notes. |
| "The copilot is off" when the session starts | The configuration, the key, the notes folder or your agreement is missing; the text says which. | Correct it and start again. |
| "no recap" | The model could not be reached after the call. | The transcript is saved. Run the command that the message names. |

**The other people.**
Tell the other side that you use an assistant when your agreement with them, or the law where you are, asks for it.

## 6. Interpreting a recording

A recorded meeting or talk can be interpreted from its audio file, in real time:

```bash
uv run li start --file talk.wav
```

`li` reads WAV, FLAC and other formats that `soundfile` supports, at any sample rate.

## 7. Where transcripts are stored

Every session is saved in its own directory under `~/Library/Application Support/live-interpreter/sessions/`, with the transcript as Markdown (`transcript.md`) and JSON (`transcript.json`), and after a session with the copilot also the recap (`recap.md`, `recap.json`) and the suggestions you saw (`copilot.jsonl`).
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

## 8. Settings

All settings live in one file, `~/.config/live-interpreter/config.toml`, which is optional.
Print the settings in effect with:

```bash
uv run li config show
```

[configuration.md](configuration.md) lists every setting: the caption lines, the default source, the microphone, the engines to use and their order.
