#!/bin/bash
# Tatsuki's Desk — Screen Nudge: the screen turns gray while a Not-work app or site stays in front. Run from anywhere:
#   bash desk/nudge-setup.sh              build (only when missing or older) and start
#   bash desk/nudge-setup.sh --rebuild    build again (macOS asks once more to let it read the browser's tab)
#   bash desk/nudge-setup.sh --uninstall  stop, give the colour back, remove
# Installs for this user (no sudo):
#   ~/Applications/TatsukiNudge.app   desk/app/nudge.swift. Reads and writes desk/data/glance/nudge only.
#   com.tatsuki.desk.nudge            starts at login and again if it stops.
# The first time a browser is in front, macOS asks "TatsukiNudge wants to control Google Chrome" (to read the tab's
# site name). Without it, sites cannot be told apart and only apps count.
set -euo pipefail

DESK="$(cd "$(dirname "$0")" && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
LABEL="com.tatsuki.desk.nudge"
APP="$HOME/Applications/TatsukiNudge.app"
BIN="$APP/Contents/MacOS/TatsukiNudge"
DATA="$DESK/data/glance/nudge"
UID_="$(id -u)"
VERSION=10

stop() {
  launchctl bootout "gui/$UID_/$LABEL" 2>/dev/null || true
  pkill -x TatsukiNudge 2>/dev/null || true
}
if [[ "${1:-}" == "--uninstall" ]]; then
  stop
  [[ -x "$BIN" ]] && "$BIN" --off || true
  rm -f "$AGENTS/$LABEL.plist"; rm -rf "$APP"
  echo "Screen Nudge を削除しました。"; exit 0
fi
command -v swiftc >/dev/null || { echo "swiftc が見つかりません。xcode-select --install を実行してください。"; exit 1; }
mkdir -p "$AGENTS" "$HOME/Applications" "$DATA"
chmod 700 "$DATA"

have="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$APP/Contents/Info.plist" 2>/dev/null || echo 0)"
if [[ ! -x "$BIN" || "$have" != "$VERSION" || "${1:-}" == "--rebuild" ]]; then
  stop
  WORK="$(mktemp -d "${TMPDIR:-/tmp}/nudge.XXXXXX")"
  trap 'rm -rf "$WORK"' EXIT
  mkdir -p "$WORK/App.app/Contents/MacOS"
  swiftc -O -framework Cocoa "$DESK/app/nudge.swift" -o "$WORK/App.app/Contents/MacOS/TatsukiNudge" -module-cache-path "$WORK/mc"
  cat > "$WORK/App.app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Screen Nudge</string>
  <key>CFBundleIdentifier</key><string>com.tatsuki.desk.nudge</string>
  <key>CFBundleExecutable</key><string>TatsukiNudge</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSUIElement</key><true/>
  <key>NSAppleEventsUsageDescription</key><string>Screen Nudge reads the site name and the title of the tab in front. Titles of pages you stay on are sent to Claude to tell work from time-wasting reading (never mail, banking, messaging or private windows).</string>
</dict></plist>
PLIST
  codesign --force --sign - "$WORK/App.app" 2>/dev/null || true
  rm -rf "$APP"
  mv "$WORK/App.app" "$APP"
fi

cat > "$AGENTS/$LABEL.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$BIN</string><string>--data</string><string>$DATA</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>LimitLoadToSessionType</key><string>Aqua</string>
</dict></plist>
PLIST
launchctl bootout "gui/$UID_/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$UID_" "$AGENTS/$LABEL.plist"
echo "Screen Nudge を入れました（$APP）。"
