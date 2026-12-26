#!/bin/bash
# 試作：通話の相手の声を録るアプリ。作り直すと録音の許可が外れるので、無いときだけ作る（--rebuild で作り直す、--uninstall で消す）
set -euo pipefail
cd "$(dirname "$0")/app"
APP="$HOME/Applications/TatsukiCallTap.app"
[ "${1:-}" = "--uninstall" ] && { rm -rf "$APP"; echo "Removed"; exit 0; }
if [ "${1:-}" = "--rebuild" ] || [ ! -x "$APP/Contents/MacOS/TatsukiCallTap" ]; then
  mkdir -p "$APP/Contents/MacOS"
  swiftc -O -target "$(uname -m)-apple-macos14.4" -framework CoreAudio -framework AVFoundation calltap.swift -o "$APP/Contents/MacOS/TatsukiCallTap"
  cp calltap-info.plist "$APP/Contents/Info.plist"
  codesign -f -s - --options runtime -i com.tatsuki.desk.calltap "$APP"
fi
echo "Ready: $APP"
