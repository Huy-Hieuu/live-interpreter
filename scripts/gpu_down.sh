#!/usr/bin/env bash
# Stop what scripts/gpu_up.sh started: the engine, then the LLM server.
set -euo pipefail

run_dir=${LI_RUN_DIR:-$HOME/.local/state/live-interpreter}

stop() {
  local name=$1 pid_file=$run_dir/$1.pid pid
  if [[ ! -f $pid_file ]]; then
    echo "gpu_down: $name is not running"
    return
  fi
  pid=$(cat "$pid_file")
  if kill -0 "$pid" 2>/dev/null; then
    kill "$pid"
    for _ in $(seq 30); do
      kill -0 "$pid" 2>/dev/null || break
      sleep 1
    done
    if kill -0 "$pid" 2>/dev/null; then
      kill -9 "$pid"
    fi
    echo "gpu_down: stopped $name"
  else
    echo "gpu_down: $name was not running"
  fi
  rm -f "$pid_file"
}

stop engine
stop llm
