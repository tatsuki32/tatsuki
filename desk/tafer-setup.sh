#!/bin/bash
# tafer — the post queue as its own Mac app. Run from anywhere:  bash desk/tafer-setup.sh
# Builds ~/Applications/tafer.app from desk/app/main.swift (with -D TAFER) and puts an alias on the Desktop.
# It is the Desk's window opened on http://localhost:4747/?app=tafer#queue: the queue, Post Studio and its Ideas only.
# Needs the Desk server (com.tatsuki.desk.server); the app starts it when it is not running. No permission prompt.
# Remove with: bash desk/tafer-setup.sh --uninstall
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/Applications/tafer.app"
if [[ "${1:-}" == "--uninstall" ]]; then
  pkill -x tafer 2>/dev/null || true
  rm -rf "$APP"; rm -f "$HOME/Desktop/tafer.app"
  echo "tafer を削除しました。"; exit 0
fi
command -v swiftc >/dev/null || { echo "swiftc が見つかりません。xcode-select --install を実行してください。"; exit 1; }

WORK="$(mktemp -d "${TMPDIR:-/tmp}/tafer.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/App.app/Contents/MacOS" "$WORK/App.app/Contents/Resources"
swiftc -O -D TAFER -framework Cocoa -framework WebKit "$HERE/app/main.swift" -o "$WORK/App.app/Contents/MacOS/tafer"
cat > "$WORK/App.app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>tafer</string>
  <key>CFBundleDisplayName</key><string>tafer</string>
  <key>CFBundleIdentifier</key><string>com.tatsuki.desk.tafer</string>
  <key>CFBundleExecutable</key><string>tafer</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
PLIST
if swift "$HERE/app/icon.swift" "$WORK/icon.png" tafer 2>/dev/null; then
  SET="$WORK/AppIcon.iconset"; mkdir -p "$SET"
  for s in 16 32 128 256 512; do
    sips -z "$s" "$s" "$WORK/icon.png" --out "$SET/icon_${s}x${s}.png" >/dev/null
    sips -z "$((s*2))" "$((s*2))" "$WORK/icon.png" --out "$SET/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$SET" -o "$WORK/App.app/Contents/Resources/AppIcon.icns" || true
fi
codesign --force --sign - "$WORK/App.app" 2>/dev/null || true
mkdir -p "$HOME/Applications"
pkill -x tafer 2>/dev/null || true
rm -rf "$APP"
mv "$WORK/App.app" "$APP"
ln -sfn "$APP" "$HOME/Desktop/tafer.app"
echo "tafer を入れました（$APP、デスクトップに別名）。"
