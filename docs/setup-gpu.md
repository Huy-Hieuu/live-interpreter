# Setting up a GPU server

This guide runs the engine on your own Linux server with an NVIDIA GPU and connects the Mac to it.
Speech recognition runs in the engine with faster-whisper, and translation runs in vLLM next to it.
Nothing runs in containers, and nothing listens on a public address: the Mac reaches the engine through an SSH tunnel.

```mermaid
flowchart LR
    mac["Mac: li app or li start"] -->|"ws://127.0.0.1:9443"| tunnel["SSH tunnel"]
    tunnel -->|"127.0.0.1:8765, token"| engine["li engine --profile gpu"]
    engine -->|"127.0.0.1:8000"| vllm["vLLM"]
```

## Requirements

- Linux with an NVIDIA GPU, a recent driver and CUDA 12.
  Whisper large-v3 needs about 4 GB of GPU memory and the default translation model, Gemma 4 26B-A4B in 16 bits, about 52 GB, so the defaults need an 80 GB GPU.
  On a smaller GPU, serve a quantized or smaller model (step 3).
- SSH access from the Mac.
- [uv](https://docs.astral.sh/uv/), Python 3.12, `git` and `curl`.
- About 60 GB of free disk space for the models.

## 1. Install on the server

```bash
git clone https://github.com/Huy-Hieuu/live-interpreter.git
cd live-interpreter
uv sync --extra engine-cuda
uv tool install vllm
```

vLLM is installed as its own tool, so its many dependencies stay out of the engine's environment.

## 2. Choose a token

The engine accepts only clients that present the token.
Create one and keep it in the environment of both the server and the Mac:

```bash
openssl rand -hex 32
export LI_ENGINE_TOKEN=<the token>
```

Put the `export` line in a file only you can read, for example `~/.config/live-interpreter/token.sh` with mode 600, and source it from your shell profile.
Never commit the token.

## 3. Start the LLM server and the engine

```bash
scripts/gpu_up.sh
```

The script:

1. Starts vLLM with the translation model on `127.0.0.1:8000` and waits until it answers.
   The first start downloads the model weights, which takes a while.
   vLLM takes 80 percent of the GPU memory and short contexts, which leaves room for Whisper.
2. Runs `li setup --profile gpu`, which downloads Whisper large-v3 and Silero once and checks that vLLM serves the translation model.
3. Starts `li engine --profile gpu` on `127.0.0.1:8765` with the token and waits until its health check says `ready`.

It ends with `engine ready on 127.0.0.1:8765` and the tunnel command for the Mac.
Logs and pid files are in `~/.local/state/live-interpreter`.
Run the script again at any time: it keeps what is already running.
Environment variables at the top of the script change the profile, ports, translation model and vLLM options, for example `LI_VLLM_ARGS="--gpu-memory-utilization 0.6 --max-model-len 4096"`.

To use another translation model, set the same name in `LI_LLM_MODEL` and in the `gpu` profile of the server's configuration (see [configuration.md](configuration.md)).

## 4. Open the tunnel from the Mac

```bash
ssh -N -L 9443:127.0.0.1:8765 <user>@<server>
```

Leave it running.
Port 9443 on the Mac now leads to the engine on the server, encrypted by SSH.
Check it from another terminal on the Mac:

```bash
curl http://127.0.0.1:9443/health
```

The answer contains `"state": "ready"` and `"profile": "gpu"`.

## 5. Use the GPU engine from the Mac

Add the server to the Mac's configuration, `~/.config/live-interpreter/config.toml`, before the local engine:

```toml
[client]
endpoints = ["gpu", "local"]

[endpoints.gpu]
url = "ws://127.0.0.1:9443"
token_env = "LI_ENGINE_TOKEN"
```

With `LI_ENGINE_TOKEN` set on the Mac too, run a first session on a public sample:

```bash
uv run li eval fetch
uv run li start --file "$(ls eval/cache/fleurs/*.wav | head -1)" --no-ui
```

The status line says `live on gpu`, and the terminal shows the Vietnamese produced by the GPU engine.

Sessions use the first endpoint in `client.endpoints` that answers within 3 seconds.
When the tunnel or the server goes down during a session, the client switches to the local engine without losing speech and stays on it until the session ends; the status shows `live on local (fallback)`.

## 6. Stop

```bash
scripts/gpu_down.sh
```

It stops the engine, then vLLM.
Close the tunnel with Ctrl-C on the Mac.

## Measuring the GPU engine

With the tunnel open, the evaluation runs against the server like against the local engine:

```bash
uv run li eval run --url ws://127.0.0.1:9443 --token-env LI_ENGINE_TOKEN
uv run li eval check eval/reports/<the new report>.json
```

To record the `gpu` baseline, run the evaluation to the baseline file, check it, and run the translation check set on the server:

```bash
uv run li eval run --url ws://127.0.0.1:9443 --token-env LI_ENGINE_TOKEN --out eval/baselines/gpu.json
uv run li eval check eval/baselines/gpu.json
```

```bash
uv run li eval cases --profile gpu   # on the server, next to vLLM
```

Commit `eval/baselines/gpu.json` once the word error rate is at most 8 percent, chrF is at least 50 and every case passes.

Caption latency needs the complete client, so it runs on the Mac with a configuration whose first endpoint is the tunnel (see `[endpoints.<name>]` in [configuration.md](configuration.md)):

```bash
uv run li eval run --client --out eval/reports/gpu-client.json
uv run li eval check eval/reports/gpu-client.json
```

See [evaluation.md](evaluation.md) for the report and its limits.
