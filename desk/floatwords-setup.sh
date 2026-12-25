#!/bin/bash
# Tatsuki's Desk — Floating words over every app (TatsukiWords). Run from anywhere:
#   bash desk/floatwords-setup.sh              build (only when missing or older) and start
#   bash desk/floatwords-setup.sh --rebuild    build again
#   bash desk/floatwords-setup.sh --uninstall  stop and remove
# Installs for this user (no sudo, no permission to grant):
#   ~/Applications/TatsukiWords.app   desk/app/floatwords.swift. Shows http://127.0.0.1:4747/floatwords-overlay.html
#   com.tatsuki.desk.floatwords       starts at login and again if it crashes; "Quit" in its menu keeps it off until
#                                     the next login.
set -euo pipefail

DESK="$(cd "$(dirname "$0")" && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
LABEL="com.tatsuki.desk.floatwords"
APP="$HOME/Applications/TatsukiWords.app"
BIN="$APP/Contents/MacOS/TatsukiWords"
UID_="$(id -u)"
VERSION=2

stop() {
  launchctl bootout "gui/$UID_/$LABEL" 2>/dev/null || true
  pkill -x TatsukiWords 2>/dev/null || true
}
if [[ "${1:-}" == "--uninstall" ]]; then
  stop
  rm -f "$AGENTS/$LABEL.plist"; rm -rf "$APP"
  echo "Floating words (Mac) を削除しました。"; exit 0
fi
command -v swiftc >/dev/null || { echo "swiftc が見つかりません。xcode-select --install を実行してください。"; exit 1; }
mkdir -p "$AGENTS" "$HOME/Applications"

have="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleVersion' "$APP/Contents/Info.plist" 2>/dev/null || echo 0)"
if [[ ! -x "$BIN" || "$have" != "$VERSION" || "${1:-}" == "--rebuild" ]]; then
  stop
  WORK="$(mktemp -d "${TMPDIR:-/tmp}/floatwords.XXXXXX")"
  trap 'rm -rf "$WORK"' EXIT
  mkdir -p "$WORK/App.app/Contents/MacOS"
  swiftc -O -framework Cocoa -framework WebKit "$DESK/app/floatwords.swift" -o "$WORK/App.app/Contents/MacOS/TatsukiWords" -module-cache-path "$WORK/mc"
  cat > "$WORK/App.app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Floating words</string>
  <key>CFBundleIdentifier</key><string>com.tatsuki.desk.floatwords</string>
  <key>CFBundleExecutable</key><string>TatsukiWords</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSUIElement</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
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
  <key>ProgramArguments</key><array><string>$BIN</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>LimitLoadToSessionType</key><string>Aqua</string>
</dict></plist>
PLIST
launchctl bootout "gui/$UID_/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$UID_" "$AGENTS/$LABEL.plist"
echo "Floating words (Mac) を入れました（$APP）。メニューバーの Aa から止められます。"
