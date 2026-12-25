# Configuration

The client (`li`) and the engine (`li engine`) read one TOML file.
Its location is, in this order: the `--config` option, the `LI_CONFIG` environment variable, or `~/.config/live-interpreter/config.toml` (`$XDG_CONFIG_HOME` is respected).
The file is optional: without it the built-in defaults apply.

Settings are applied in this order, each one overriding the previous:

1. Built-in defaults.
2. The configuration file.
3. Command-line options of the command you run, for example `li start --mic`.

A named endpoint or profile in the file replaces the built-in one of the same name; other sections are merged key by key.
Unknown sections and keys are errors, so a typo never goes unnoticed.

Run `li config show` to print the effective configuration.
Secret values are masked; for each `token_env` it says only whether the variable is set.

## Example

```toml
[client]
endpoints = ["gpu", "local"]                   # order of preference
data_dir = "~/Documents/live-interpreter"      # where sessions are saved

[endpoints.gpu]
url = "ws://127.0.0.1:9443"                    # SSH tunnel to the GPU server
token_env = "LI_ENGINE_TOKEN"                  # environment variable that holds the token

[endpoints.local]
managed = true                                 # the client starts and stops this engine
profile = "mac"

[capture]
source = "system"
mic = false

[captions]
lines = 3
show_original = false
show_mic = false

[engine]
host = "127.0.0.1"
port = 8765
token_env = "LI_ENGINE_TOKEN"

[debug]
log_text = false

[profiles.mac]
asr = { adapter = "parakeet-mlx", model = "mlx-community/parakeet-tdt-0.6b-v2", step_ms = 1000 }
mt = { adapter = "openai", base_url = "http://127.0.0.1:11434/v1", model = "gemma4:e2b", reasoning_effort = "none", timeout_ms = 3000 }

[profiles.gpu]
asr = { adapter = "faster-whisper", model = "large-v3", device = "cuda", step_ms = 500 }
mt = { adapter = "openai", base_url = "http://127.0.0.1:8000/v1", model = "example-26b", timeout_ms = 1500 }
```

The `mac` profile above is the built-in default.
The `gpu` model names are placeholders; the evaluation runs choose the defaults.

## Sections

### `[client]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `endpoints` | list of strings | `["local"]` | Engine endpoints in order of preference; each names an `[endpoints.<name>]` table. |
| `data_dir` | string | per-user application data directory | Where sessions are saved, one directory per session under `sessions/`. On macOS the default is `~/Library/Application Support/live-interpreter`, elsewhere `~/.local/share/live-interpreter`. |

### `[endpoints.<name>]`

An endpoint is either a running engine at a URL or a local engine that the client manages.

| Key | Type | Meaning |
| --- | --- | --- |
| `url` | string | WebSocket address of a running engine, `ws://host:port`. |
| `managed` | boolean | `true` when the client starts and stops the engine itself. |
| `profile` | string | Engine profile of a managed endpoint. |
| `token_env` | string | Environment variable that holds the engine's token. |

Give either `url` or `managed = true`.
The built-in endpoint `local` is managed and uses the `mac` profile.

#### Endpoint choice and failover

At the start of a session the client asks each endpoint in `client.endpoints` order whether it is ready, waiting at most 3 seconds for each, and uses the first ready one.
A managed endpoint is started on demand, so a list with only `local` never connects to another machine.
The status shows the endpoint in use, with `(fallback)` when it is not the first in the list, and each transcript records the engines it used.

When the engine in use closes the connection or sends nothing for 10 seconds, the client moves to the next endpoint in the list, wrapping round to the start, and sends again all audio after the last committed position, up to 60 seconds.
Translations that the failed engine still owed are marked as failed.
The session stays on the new endpoint until it fails too; the next session starts again from the first endpoint.
A managed engine that crashes is restarted at most three times per session.
While no endpoint is ready, the status says captions are interrupted and the client keeps trying; audio older than 60 seconds is then dropped and recorded as a gap.

### `[capture]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `source` | string | `"system"` | Playback source: `"system"` for all system audio, or `"app:<name>"` for one application. |
| `mic` | boolean | `false` | Whether to capture the microphone as a second source. |

`li start --source` and `li start --mic` override these keys for one session.
An application name matches the name or the bundle identifier that `li apps` shows, ignoring case; a unique part of the name also works.
The capture helper is found through the `LI_AUDIOTAP` environment variable, then `audiotap` on the `PATH`, then the build output in `native/audiotap/.build/release`.

### `[captions]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `lines` | integer | `3` | Number of caption lines, 1 to 10. |
| `show_original` | boolean | `false` | Whether to show the English original and the live partial text with the translation. |
| `show_mic` | boolean | `false` | Whether to show captions of the microphone as well; the transcript always keeps them. |

The caption window's text size, background opacity, place, size and "Show original" choice are changed from its right-click menu, by dragging it and from its bottom-right corner.
They are kept in `captions.json` in the data directory and win over `show_original` once set.

### `[engine]`

Read by `li engine`; command-line options such as `--port` override it.

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `host` | string | `"127.0.0.1"` | Listen address. Any address other than loopback requires a token. |
| `port` | integer | `8765` | Listen port. |
| `token_env` | string | `"LI_ENGINE_TOKEN"` | Environment variable that holds the token clients must present. |

### `[copilot]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `enabled` | boolean | `false` | Whether the meeting copilot runs. |
| `model` | string | `"local"` | The `[models.<name>]` table it uses. |
| `notes` | string | `""` | The folder in `contexts/` of the data directory whose Markdown, text, Word and PDF files the copilot reads; `li start --copilot NAME` sets it for one session. |
| `requests_per_hour` | integer | `400` | After this many requests in an hour it answers only when you ask it. |

Ollama reads only 4,096 tokens at once unless it is started with a larger `OLLAMA_CONTEXT_LENGTH`, and cuts the rest without a word.
When your notes need more, `li copilot check` and the status line of the session say so.

`li copilot check` shows who receives the text of a call, asks for your agreement when that is not this Mac, and times one invented question.
The agreement is kept per recipient in `copilot-agreements.json` in the data directory; delete the file to be asked again.

### `[hotkeys]`

System-wide keys while a session with the copilot runs.
Each is one of `ctrl`, `option`, `shift` and `cmd` or several, and a letter or digit, joined with `+`; an empty string switches it off.
Letters mean their place on the American keyboard layout.

| Key | Default | Meaning |
| --- | --- | --- |
| `help` | `"ctrl+option+h"` | Help me now; again for another way to say it. |
| `asked` | `"ctrl+option+w"` | What did they just ask? |
| `say` | `"ctrl+option+e"` | Say this in English. |
| `dismiss` | `"ctrl+option+x"` | Dismiss the suggestion. |

A combination that is invalid or reserved by another program is named when the session starts, and the others work.
macOS does not report every program that also listens to the same keys.

### `[models.<name>]`

Text models for the copilot.
A mistake here never stops captions; the copilot stays off and the message names the setting.

| Kind | Keys | Who receives the text |
| --- | --- | --- |
| `openai` | `base_url`, `model`, optional `api_key_env` and `reasoning_effort` | Nobody for an address on this Mac, else the host in `base_url`, which must use `https://`. |
| `anthropic` | `model`, `api_key_env` | Anthropic |
| `command` | `command`, `recipient`, optional `hosts` | What `recipient` says; use `"local"` when the text stays on this Mac. |

The built-in table `local` uses the same Ollama model as the translation.
To use a cloud model with your own key:

```toml
[copilot]
model = "claude"

[models.claude]
kind = "anthropic"
model = "claude-sonnet-5-5"
api_key_env = "ANTHROPIC_API_KEY"
```

[The scores](evaluation.md) are the reason for this model: a smaller one answers a little earlier, but it misses questions and invents small extras.

A command is a program that reads and writes lines of JSON, in the dialect of `omp --mode rpc`.
Its `{system_file}` argument is replaced by the path of a private file with the instructions and notes, which other programs cannot see in the list of processes.
`hosts` lists what it may contact, for `scripts/check_privacy.py`:

```toml
[models.omp]
kind = "command"
command = ["omp", "--mode", "rpc", "--model", "anthropic/claude-sonnet-5-5", "--thinking", "off", "--system-prompt", "{system_file}", "--no-tools", "--no-session", "--no-skills", "--no-rules", "--no-context-files", "--no-extensions"]
recipient = "Anthropic"
hosts = ["api.anthropic.com"]
```

### `[debug]`

| Key | Type | Default | Meaning |
| --- | --- | --- | --- |
| `log_text` | boolean | `false` | Write the text of every final and translation to the engine log, for debugging only. |

Logs and `metrics.json` never contain session text unless `log_text` is on.
When it is on, the engine and the client print a warning at start-up.
The log of an engine the client starts itself is `logs/engine.log` in the data directory.

### `[profiles.<name>]`

A profile names the models of an engine.
`asr` (speech recognition) is required and `mt` (translation) is optional.
Each is a table with an `adapter` name; the other keys are options of that adapter.

The `openai` translation adapter calls an OpenAI-compatible chat completions server, such as Ollama or vLLM.
Its options are `base_url` (for example `http://127.0.0.1:11434/v1`), `model`, `timeout_ms` (default 3000, the time limit of one translation; one whose first words came in time gets 1 second more) and, when the server needs a key, `api_key_env`, the environment variable that holds it.
`reasoning_effort`, when set, is sent with each request; the `mac` profile sets it to `"none"` because Gemma 4 in Ollama otherwise thinks about short inputs such as "Okay." until the token limit and returns no translation.
Leave it unset for models without reasoning, which reject it.

On Apple Silicon, follow [setup-mac.md](setup-mac.md): `uv run li setup --profile mac` downloads the recognition model and Silero and pulls the translation model into Ollama.
The `mac` recognition adapter, `parakeet-mlx`, runs NVIDIA Parakeet TDT on MLX and takes `model` (default `mlx-community/parakeet-tdt-0.6b-v2`, English only) and `step_ms` (1000 in this profile).
The earlier default, `mlx-whisper` with `model = "mlx-community/whisper-large-v3-turbo"`, is still available; measure both with `li eval run` before you switch.
The engine reads those models from the user cache and the local LLM server, and does not download anything during a session.
If the LLM server does not answer, the engine still starts, reports translation as unavailable and uses it again as soon as the server answers.
When the server answers, when a session starts and again after a translation times out, the engine has it load the model in the background, because Ollama unloads idle models; during a session it also keeps the model loaded.
Translations that arrive during the load (about 10 seconds on a Mac) fail.
`uv run li doctor` checks each endpoint, the models and the LLM server, and prints a fix for each problem.
The built-in profile `fake` uses deterministic fake models for tests: one numbered word per 400 ms of sound and a reversible fake translation.

The built-in profile `gpu` is for an NVIDIA GPU server; follow [setup-gpu.md](setup-gpu.md).
Its recognition adapter, `faster-whisper`, takes `model` (default `large-v3`), `device` (default `cuda`), `compute_type` (default `float16`), `beam_size` (default 5) and `step_ms` (500 in this profile).
Its translation model is served by vLLM at `http://127.0.0.1:8000/v1` with a time limit of 1500 ms.

## Keys and secrets

Put secret values in the process environment or an untracked `.env` file, never in
`config.toml`. Use `api_key_env` for a translator key and `token_env` for an engine
token. Literal `api_key`, `token`, `key`, `secret` and `password` settings are rejected.
Do not put credentials in URLs or other settings.

On each config load, the app reads `.env` beside the selected `config.toml` (normally
`~/.config/live-interpreter/.env`, respecting `XDG_CONFIG_HOME`), then `.env` in the
working directory. Existing environment variables always win, including empty ones;
otherwise the config-directory file wins over the working-directory file.
The parser accepts `NAME=value`, optional `export`, single or double quotes, blank
lines and comments. Values are literal: shell commands, escapes and variable
interpolation are not evaluated. Unquoted inline comments start with whitespace and `#`.

Copy the committed `.env.example` to either location and fill in only the variables
you need. Restrict access with `chmod 600 /path/to/.env`; the app warns when the
config-directory file grants group or other access. `.env` and `.env.*` are ignored
by Git; `.env.example` contains empty values and is safe to commit. Never use
`git add -f` on a secrets file. CI also scans commits with Gitleaks.

For OpenAI, set `OPENAI_API_KEY` in the environment or `.env`, then configure:

```toml
[profiles.cloud-openai]
asr = { adapter = "parakeet-mlx", model = "mlx-community/parakeet-tdt-0.6b-v2", step_ms = 1000 }
mt = { adapter = "openai", base_url = "https://api.openai.com/v1/", model = "gpt-4.1-mini", api_key_env = "OPENAI_API_KEY", timeout_ms = 3000 }
```

For Claude through Anthropic's OpenAI-compatible endpoint, set `ANTHROPIC_API_KEY`:

```toml
[profiles.cloud-claude]
asr = { adapter = "parakeet-mlx", model = "mlx-community/parakeet-tdt-0.6b-v2", step_ms = 1000 }
mt = { adapter = "openai", base_url = "https://api.anthropic.com/v1/", model = "claude-haiku-4-5", api_key_env = "ANTHROPIC_API_KEY", timeout_ms = 3000 }
```

Set `endpoints.local.profile` to `"cloud-openai"` or `"cloud-claude"` to use it.
Diagnostics, logs and saved engine metadata mask configured secret values and
Authorization headers. Failed requests report the HTTP status or a connection
failure without echoing provider response bodies. Secret scanning and GitHub push
protection provide additional checks; keep the actual values outside Git.
