#!/bin/bash
# Tatsuki's Desk — AI Tatsuki window: Option+Space shows and hides AI Tatsuki over any app. Run from anywhere:
#   bash desk/aiwindow-setup.sh
# Installs for this user (no sudo, no permission prompt):
#   ~/Applications/TatsukiAI.app   desk/app/aiwindow.swift. Shows http://localhost:4747/?ai=1#aitatsuki only.
#   com.tatsuki.desk.aiwindow           starts it at login. Quit from its menu keeps it quit until the next login.
# Run it again any time; it rebuilds and restarts. Remove with: bash desk/aiwindow-setup.sh --uninstall
set -euo pipefail

DESK="$(cd "$(dirname "$0")" && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
LABEL="com.tatsuki.desk.aiwindow"
APP="$HOME/Applications/TatsukiAI.app"
UID_="$(id -u)"

launchctl bootout "gui/$UID_/$LABEL" 2>/dev/null || true
pkill -x TatsukiAI 2>/dev/null || true
if [[ "${1:-}" == "--uninstall" ]]; then
  rm -f "$AGENTS/$LABEL.plist"; rm -rf "$APP"
  echo "AI Tatsuki の小窓を削除しました。"; exit 0
fi
command -v swiftc >/dev/null || { echo "swiftc が見つかりません。xcode-select --install を実行してください。"; exit 1; }
mkdir -p "$AGENTS" "$HOME/Applications"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/aiwindow.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/App.app/Contents/MacOS"
swiftc -O -framework Cocoa -framework WebKit -framework Carbon "$DESK/app/aiwindow.swift" -o "$WORK/App.app/Contents/MacOS/TatsukiAI"
cat > "$WORK/App.app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>AI Tatsuki</string>
  <key>CFBundleIdentifier</key><string>com.tatsuki.desk.aiwindow</string>
  <key>CFBundleExecutable</key><string>TatsukiAI</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>LSUIElement</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
PLIST
codesign --force --sign - "$WORK/App.app" 2>/dev/null || true
rm -rf "$APP"
mv "$WORK/App.app" "$APP"

cat > "$AGENTS/$LABEL.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$APP/Contents/MacOS/TatsukiAI</string></array>
  <key>RunAtLoad</key><true/>
  <key>LimitLoadToSessionType</key><string>Aqua</string>
</dict></plist>
PLIST
launchctl bootstrap "gui/$UID_" "$AGENTS/$LABEL.plist"
echo "AI Tatsuki の小窓を入れました（$APP）。Option+Space で出し入れ。"
