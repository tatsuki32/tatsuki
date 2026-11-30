#!/bin/bash
# Builds ~/Applications/TatsukiSpeech.app (desk/app/speechtail.swift): live, on-device speech-to-text for desk/voice.py.
# Building it again drops macOS's speech recognition permission, so it is only built when missing (pass --force to rebuild).
set -euo pipefail
cd "$(dirname "$0")"
APP="$HOME/Applications/TatsukiSpeech.app"
if [ -x "$APP/Contents/MacOS/TatsukiSpeech" ] && [ "${1:-}" != "--force" ]; then echo "TatsukiSpeech is there"; exit 0; fi
mkdir -p "$APP/Contents/MacOS"
swiftc -O -framework Speech -framework AVFoundation app/speechtail.swift -o "$APP/Contents/MacOS/TatsukiSpeech"
cp app/speechtail-info.plist "$APP/Contents/Info.plist"
codesign -f -s - -i com.tatsuki.desk.speech "$APP"
echo "built $APP"
