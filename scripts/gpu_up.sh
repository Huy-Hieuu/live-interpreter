#!/usr/bin/env bash
# Start the GPU server side of live-interpreter without containers: the LLM server (vLLM)
# and `li engine`, both on 127.0.0.1 only, the engine with a token. The Mac reaches the
# engine through an SSH tunnel; see docs/setup-gpu.md. Stop both with scripts/gpu_down.sh.
#
# Settings, from the environment:
#   LI_ENGINE_TOKEN   required: the token clients must present
#   LI_PROFILE        engine profile (default gpu)
#   LI_ENGINE_PORT    engine port (default 8765)
#   LI_START_LLM      1 to start vLLM (default), 0 when the LLM server runs elsewhere
#   LI_LLM_MODEL      model vLLM serves (default google/gemma-4-26B-A4B-it); must match
#                     the profile's translation model
#   LI_LLM_PORT       vLLM port (default 8000)
#   LI_VLLM           vLLM command (default vllm)
#   LI_VLLM_ARGS      vLLM options (default: 80 percent of the GPU memory and short
#                     contexts, leaving room for Whisper)
#   LI_RUN_DIR        pid and log files (default ~/.local/state/live-interpreter)
#   LI_BIN            the li command (default .venv/bin/li of this checkout)
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
profile=${LI_PROFILE:-gpu}
port=${LI_ENGINE_PORT:-8765}
start_llm=${LI_START_LLM:-1}
llm_model=${LI_LLM_MODEL:-google/gemma-4-26B-A4B-it}
llm_port=${LI_LLM_PORT:-8000}
vllm=${LI_VLLM:-vllm}
vllm_args=${LI_VLLM_ARGS:---gpu-memory-utilization 0.8 --max-model-len 4096}
run_dir=${LI_RUN_DIR:-$HOME/.local/state/live-interpreter}
li=${LI_BIN:-$root/.venv/bin/li}

die() { echo "gpu_up: $*" >&2; exit 1; }
running() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }

# wait_for <what> <url> <seconds> <pid file> <log> [pattern]: until the URL answers (and its
# body matches the pattern); fails early when the process exits.
wait_for() {
  local what=$1 url=$2 seconds=$3 pid_file=$4 log=$5 pattern=${6:-}
  local deadline=$((SECONDS + seconds)) body
  echo "gpu_up: waiting for $what (log: $log)"
  while ((SECONDS < deadline)); do
    if body=$(curl -fsS --max-time 2 "$url" 2>/dev/null) && [[ -z $pattern || $body =~ $pattern ]]; then
      return 0
    fi
    running "$pid_file" || { tail -n 20 "$log" >&2; die "$what exited"; }
    sleep 2
  done
  tail -n 20 "$log" >&2
  die "$what is not ready after $seconds seconds"
}

[[ -n ${LI_ENGINE_TOKEN:-} ]] || die "set LI_ENGINE_TOKEN to the token clients must present"
[[ -x $li ]] || die "$li not found; run uv sync --extra engine-cuda in $root"
mkdir -p "$run_dir"

if [[ $start_llm == 1 ]]; then
  if running "$run_dir/llm.pid"; then
    echo "gpu_up: the LLM server is already running"
  else
    command -v "$vllm" >/dev/null || die "$vllm not found; see docs/setup-gpu.md"
    # shellcheck disable=SC2086  # vllm_args holds several options
    nohup "$vllm" serve "$llm_model" --host 127.0.0.1 --port "$llm_port" $vllm_args \
      >"$run_dir/llm.log" 2>&1 </dev/null &
    echo $! >"$run_dir/llm.pid"
  fi
  # The first start downloads the model weights.
  wait_for "the LLM server" "http://127.0.0.1:$llm_port/v1/models" 3600 \
    "$run_dir/llm.pid" "$run_dir/llm.log"
fi

# Downloads only what is missing, and checks that the LLM server serves the model.
"$li" setup --profile "$profile"

if running "$run_dir/engine.pid"; then
  echo "gpu_up: the engine is already running"
else
  nohup "$li" engine --profile "$profile" --host 127.0.0.1 --port "$port" \
    >"$run_dir/engine.log" 2>&1 </dev/null &
  echo $! >"$run_dir/engine.pid"
fi
wait_for "the engine" "http://127.0.0.1:$port/health" 900 \
  "$run_dir/engine.pid" "$run_dir/engine.log" '"state": ?"ready"'

echo "gpu_up: engine ready on 127.0.0.1:$port with profile $profile"
echo "gpu_up: on the Mac: ssh -N -L 9443:127.0.0.1:$port <this server>"
