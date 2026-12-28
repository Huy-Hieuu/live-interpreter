# Setting up on a Mac

The live app, `li app`, needs only the first part of this page.
The rest installs the local engine for captions in the terminal, `li start`, on a Mac with Apple Silicon.
There, speech recognition runs in the engine with NVIDIA Parakeet on MLX, and translation runs in Ollama next to it.
After setup, sessions in the terminal need no internet connection.

## The live app

You need macOS 26 or newer, the Swift toolchain of Xcode or the Command Line Tools, [uv](https://docs.astral.sh/uv/), and the `omp` command with a login for Anthropic.

```bash
git clone https://github.com/Huy-Hieuu/live-interpreter.git
cd live-interpreter
uv sync --extra client
uv run li app
```

`li app` builds the app, installs it as "Trợ lý cuộc gọi" in the `Applications` folder of your home directory and opens it.
The first build takes about a minute.
The app names this copy of the project, so keep the folder where it is, or run `li app` again after you moved it.
After an update of the project, run `li app` again: it builds only when the source of the app has changed.
The app asks for its permissions at the first start; see [permissions.md](permissions.md).
The [user guide](user-guide.md#2-a-call-with-the-live-app) explains a call.

## Requirements for the local engine

- A Mac with Apple Silicon (M1 or newer) and macOS 14.2 or newer.
- 16 GB of memory: the recognition and translation models together use about 7 GB.
- About 8 GB of free disk space for the models.
- [uv](https://docs.astral.sh/uv/) and Python 3.12.

## 1. Install the project

```bash
git clone https://github.com/Huy-Hieuu/live-interpreter.git
cd live-interpreter
uv sync --extra client --extra engine-mlx
```

## 2. Install and start Ollama

Ollama is the local LLM server that translates.

```bash
brew install ollama
ollama serve
```

Instead of `ollama serve` in a terminal, you can install the Ollama app from [ollama.com](https://ollama.com), which starts the server at login.
The engine expects it at `http://127.0.0.1:11434`, the Ollama default.
Ollama answers only on this Mac unless you change `OLLAMA_HOST`; keep it that way.

## 3. Download the models

With Ollama running:

```bash
uv run li setup --profile mac
```

This is the only step that downloads models:

- Silero voice activity detection (about 2 MB) into `~/Library/Caches/live-interpreter`.
- Parakeet TDT 0.6B v2 for MLX (about 2.5 GB on disk, 1.2 GB in memory) into the Hugging Face cache, `~/.cache/huggingface`.
- The translation model, `gemma4:e2b` (about 4.6 GB), into Ollama.

It ends with `mac recognition ready` and `mac translation ready`.
Running it again downloads only what is missing.

## 4. Check the installation

```bash
uv run li doctor
```

Each line starts with `ok` or `FAIL`, and every failed item is followed by the fix.
Typical problems:

| Problem | Fix |
| --- | --- |
| `the LLM server at http://127.0.0.1:11434/v1 does not answer` | Start Ollama: open the app or run `ollama serve`. |
| `gemma4:e2b is not on the LLM server` | Run `uv run li setup --profile mac` again. |
| `parakeet_mlx is not installed` | Run `uv sync --extra engine-mlx`. |
| `not downloaded` | Run `uv run li setup --profile mac`. |

If Ollama is not running when a session starts, captions still appear in English and translation starts as soon as Ollama answers.

## 5. Run a first session on a file

Fetch the public evaluation samples and interpret one of them:

```bash
uv run li eval fetch
uv run li start --file "$(ls eval/cache/fleurs/*.wav | head -1)"
```

The terminal shows the English text and its Vietnamese translation, segment by segment.
To confirm that nothing needs the internet, switch Wi-Fi off and run the same command again.

## 6. Run a live session

Live capture needs macOS 14.2 or newer and the capture helper, built once with the Swift toolchain of Xcode or the Command Line Tools:

```bash
native/audiotap/build.sh
uv run li start
```

Build the helper again after an update of `li` that changes it; a message says so when it is too old.

The session interprets everything the Mac plays.
To interpret one application only, list the running applications and pick one by name:

```bash
uv run li apps
uv run li start --source "app:Google Chrome"
```

Add `--mic` to interpret your own voice as well, as the source `mic`.
The first live session asks for permissions; see [permissions.md](permissions.md).
Stop the session with Ctrl-C.

## Using another translation model

The translation model is configuration.
To try another Ollama model, pull it with `ollama pull <model>` or set it in the configuration and run `li setup` again:

```toml
[profiles.mac]
mt = { adapter = "openai", base_url = "http://127.0.0.1:11434/v1", model = "<model>", reasoning_effort = "none", timeout_ms = 3000 }
```

See [configuration.md](configuration.md) for every option and [evaluation.md](evaluation.md) to measure a model before you switch.
