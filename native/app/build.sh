#!/bin/sh
# Build the app into native/app/.build; `li app` installs and opens it.
set -eu
cd "$(dirname "$0")"
swift build -c release
app=".build/Trợ lý cuộc gọi.app"
rm -rf "$app"
mkdir -p "$app/Contents/MacOS"
cp Info.plist "$app/Contents/Info.plist"
cp .build/release/LiveInterpreter "$app/Contents/MacOS/"
codesign --force --sign - "$app"
echo "built: $(pwd)/$app"
