#!/bin/bash
# Tatsuki Clean Mic: build the menu bar app and start it at login.
#   bash desk/cleanmic-setup.sh            build (only if missing) and start
#   bash desk/cleanmic-setup.sh --rebuild  build again (macOS will ask for the mic once more)
#   bash desk/cleanmic-setup.sh --uninstall
# The virtual mic is "Immersed" if it is installed, or BlackHole 2ch
# (https://existential.audio/blackhole/ , free; installing it needs your password).
set -e
cd "$(dirname "$0")"
APP="$HOME/Applications/TatsukiCleanMic.app"
LABEL=com.tatsuki.desk.cleanmic
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

if [ "$1" = "--help" ]; then sed -n 2,7p "$0"; exit 0; fi
if [ "$1" = "--uninstall" ]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"; rm -rf "$APP"; echo "Removed."; exit 0
fi

if [ "$1" = "--rebuild" ] || [ ! -x "$APP/Contents/MacOS/TatsukiCleanMic" ]; then
  pkill -x TatsukiCleanMic 2>/dev/null || true
  mkdir -p "$APP/Contents/MacOS"
  swiftc -O -framework AppKit -framework AVFoundation -framework CoreAudio app/cleanmic.swift -o "$APP/Contents/MacOS/TatsukiCleanMic"
  cp app/cleanmic-info.plist "$APP/Contents/Info.plist"
  codesign -f -s - -i "$LABEL" "$APP"
  echo "Built $APP"
fi

mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>/usr/bin/open</string><string>-a</string><string>$APP</string></array>
  <key>RunAtLoad</key><true/>
</dict></plist>
P
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Started. Look for 🎙✨ in the menu bar."
