#!/bin/sh
# Build the capture helper; the client finds it at native/audiotap/.build/release/audiotap.
set -eu
cd "$(dirname "$0")"
swift build -c release
echo "built: $(pwd)/.build/release/audiotap"
