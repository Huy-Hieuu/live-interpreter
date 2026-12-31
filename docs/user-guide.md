# User guide

There are two ways to use `li`:

- The live app helps you in a call in English: it shows the client's words with their meaning in Vietnamese and suggests what you could say.
- The terminal prints Vietnamese captions for anything that plays on the Mac, with models that run on your own machines.

Both save the transcript of every session in the same place.
Sections 1 to 3 are about the app, and sections 4 to 6 about the terminal.

## 1. Install

You need a Mac with Apple Silicon and [uv](https://docs.astral.sh/uv/).
The live app needs macOS 26 or newer, the Swift toolchain of Xcode or the Command Line Tools, and the `omp` command with a login for Anthropic.
The app runs without the models of section 4.

```bash
git clone https://github.com/Huy-Hieuu/live-interpreter.git
cd live-interpreter
uv sync --extra client
```

## 2. A call with the live app

Open the app:

```bash
uv run li app
```

The first time, this builds the app, which takes about a minute, and installs it as "Trợ lý cuộc gọi" in the `Applications` folder of your home directory.
Later you can open it there, or with the same command, which builds it again only when its source has changed.

The app stands at the right edge of the screen, above other windows and above applications in full screen.

**Start.**
Choose the notes for this client, or "Không dùng ghi chú", and press the big button "Bắt đầu nghe".
The first time the button says "Đồng ý và bắt đầu nghe": the text of the call and the chosen notes are sent to Anthropic, which translates, writes the suggestions and after the call the recap, and with this button you agree to it.
macOS then asks for the microphone and for the recording of the screen and system audio.
The app needs the second permission to hear the client, and it uses only the sound.
[permissions.md](permissions.md) shows where to switch both on later.
On the first start macOS also downloads its English speech recognition once.

To start to listen at once with the notes of one client, name the folder:

```bash
uv run li app bike-shop
```

**During the call.**

The screen has two places to look at, one above the other: the conversation, and below it the dark place with the words to say.

- The conversation reads like a chat, with the newest words at the lower edge.
  The client is on the left, in Vietnamese; your own words are on the right, in English.
  The newest message of the client also shows its English in small letters, and a press on an earlier message shows the English of that one.
  Words of the meaning that can still change are lighter.
- The dark place always has the same position and size.
  It shows the English sentence to say in large letters, its meaning in Vietnamese below it, and above it the words of the client that it answers.
  The same message of the client has a coloured left edge.
- The title of the dark place says what kind of moment it is: "Khách hỏi, nói câu này", "Có thể nói", or a warning in yellow with its reason at the lower edge ("Cẩn thận, đừng hứa", "Khách đang hiểu nhầm", "Khác với ghi chú").
  When you have answered, the words turn weak and the title reads "Chưa có câu mới".
- Suggestions come all the time, without a key.
  An earlier suggestion, or one that came too late, waits behind the small lamp beside the message that it was for; press the lamp to read it.
- When you scroll up to read back, the text stands still.
  The button "Về câu mới nhất" brings you back; it reads "Có lời mới" when something was said meanwhile.
- "Tôi nên nói gì?" or Control Option H asks what you should say now.
  While a suggestion is shown, the button is called "Câu khác" and gives another way to say it.
- In "Muốn nói gì, gõ tiếng Việt" you type Vietnamese, press Enter and get the English sentence.
  Control Option E brings you to this field from any application.
- The two small buttons at the top right pause the call and end it; ending saves the transcript.
  While the call is paused, the top row is yellow and reads "Đã tạm dừng, micro tắt", and "Nghe tiếp" goes on.
- The two bars at the top show the sound of the client and of your microphone.

In a low and wide window, or a large one, the conversation is on the left and the words to say are on the right.
The window can be as small as 340 by 300 points; it then shows the words to say and only the newest lines of the conversation.

To look at the screen without a call, open the page with an invented call in Safari, from the folder of the project:

```bash
open -a Safari "file://$PWD/src/live_interpreter/client/live/page/index.html?demo"
```

It plays about 5 minutes with every kind of moment; `&speed=4` at the end of the address plays faster, and `&at=200` begins at that second.

A suggestion can be wrong, so say only what you know is true.
Tell the other side that you use an assistant when your agreement with them, or the law where you are, asks for it.

**When the client's sound is lost.**
Sometimes the Mac gives no sound to the app although the client speaks, for example after a change of the headset.
The app then connects again by itself.
If that does not help, a banner says so, and "Nối lại" tries once more.
Until the sound is back, the app takes the client's words from the microphone when they can be heard there, and marks them, because they could also be your own.
With loudspeakers, the client's voice in the microphone is not shown a second time.

**After the call.**
The transcript is saved first, and then the model that made the suggestions writes the recap: summary, decisions, what each side promised, open questions, and a draft message to the client.
This takes a few seconds.
"Xem tóm tắt" opens the recap, and "Chép tin nhắn nháp" copies the message; read it before you send it, because the app never does.
Under each point of the recap you see when it was said and the words themselves.
A point that the transcript does not support is left out, and the recap says how many there were.
When the recap could not be written, "Viết lại" tries again, and the terminal can do it later:

```bash
uv run li recap <id>
uv run li recap <id> --message
```

`--again` writes a recap anew, `--notes bike-shop` corrects names with the notes of that client, and a session without suggestions can get a recap this way too.
A cloud model reads the whole call at once; a model on this Mac needs up to a minute for every ten minutes of talk, and it misses more than it finds.

"Xem lại nội dung" opens the transcript, and "Cuộc gọi mới" goes back to the start, also while the recap is still being written.
Closing the app ends the call, saves the transcript, switches the microphone off and ends every process of the app.

macOS recognises the speech on this Mac, and the sound is never saved or sent.

## 3. Notes for a client

Suggestions are much better with notes.
Use one folder per person or project.
You can add a client in the app, or in the terminal:

```bash
uv run li context new bike-shop
```

This creates `notes.md` in `~/Library/Application Support/live-interpreter/contexts/bike-shop/`; "Sửa ghi chú đang chọn" in the app opens the notes.
Fill it with short facts: who they are, what was agreed, prices, dates, what is not included.
You can put Word files (`.docx`), PDF files, and other Markdown and text files beside it, for example the offer you sent.
The suggestions take their facts from these notes and from the call.
Everything under a heading with the word "private" guides them but is never said, and the figures there never leave the Mac:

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

List names and terms that speech recognition gets wrong, with what it writes instead in brackets:

```markdown
## Terms
Kubernetes, Argo CD (our go see dee), Kafka (cough car)
```

The suggestions use the right word for what is in brackets, and for long terms also without brackets.
The transcript keeps what was recognised.

A single line that begins with `(private)` is private as well.
In a PDF nobody can see where a private part ends, so everything after the word is private.

Then check what can be used:

```bash
uv run li context check bike-shop
```

It shows each file with its size and its private part, and names files that cannot be read or do not fit into the limit of 24,000 characters.
A scanned PDF contains pictures and no text, so it is named too.
Files are used in the order of their names.

## 4. Captions in the terminal

`li start` prints captions for anything that plays on the Mac: a video, a talk or a meeting.
It needs macOS 14.2 or newer, 16 GB of memory, the capture helper and the local models.
To run the engine on a GPU server instead, see [setup-gpu.md](setup-gpu.md).

```bash
uv sync --extra client --extra engine-mlx
native/audiotap/build.sh
brew install ollama
ollama serve
uv run li setup --profile mac
uv run li doctor
```

`native/audiotap/build.sh` builds `audiotap`, the small helper that captures the audio the Mac plays.
Run `ollama serve` in its own terminal, or install the Ollama app instead, which starts the server at login.
`li setup` is the only step that downloads models; afterwards, these sessions work without internet.
`li doctor` prints `ok` or `FAIL` for each part, with the fix for every failure.
[setup-mac.md](setup-mac.md) explains each step and the typical problems.

Open a video with English speech, play it, and start a session:

```bash
uv run li start
```

The first start asks for System Audio Recording permission for your terminal application; allow it.
The terminal prints the English text and the Vietnamese translation of each sentence, and the state of the engine, such as `live on local`.
Ctrl-C stops the session and shows where the transcript was saved.

`li apps` lists the applications whose audio can be captured on their own, and `--mic` adds your own voice:

```bash
uv run li apps
uv run li start --source "app:zoom.us" --mic
```

The first session with the microphone asks for Microphone permission; allow it.
Say a few words at the start: the terminal has to print "microphone hears you".
A warning appears within 5 seconds when the microphone gives no signal or only silence, also in the middle of a call, and the captions of the other side go on.
Wear headphones.
With speakers, the microphone also picks up the other people, and their words end up in the transcript twice.

## 5. The copilot in the terminal

With `--copilot`, a session in the terminal also prints suggestions.
Unlike the app, it speaks up only when somebody asks you something, asks for something risky, or got something wrong.
With two or more people under `Others:` in the notes, it stays silent while they talk to each other.

The built-in setting uses the local Ollama model: nothing leaves the Mac, but it misses about four of ten moments.
A cloud model finds nearly all of them; [configuration.md](configuration.md) shows how to choose one.
Then check it:

```bash
uv run li copilot check
```

This names who receives the text of your calls, asks for your agreement, and times one invented question.
Start a session with the notes of section 3:

```bash
uv run li start --copilot bike-shop
```

The microphone is always on with the copilot, so that it knows when you answer.
The session begins with the name of who receives the text.
When you stop it, the transcript is saved first, and then the same model writes the recap of section 2.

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

Calls with the live app are saved there too.
List and manage past sessions in the terminal:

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

[configuration.md](configuration.md) lists every setting: the models of the live app, the default source, the microphone, the engines to use and their order.
