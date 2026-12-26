#!/bin/bash
# Secretary — the Secretary app (five tabs) as its own Mac app. Run from anywhere:  bash desk/secretary-app-setup.sh
# Builds ~/Applications/Secretary.app from desk/app/main.swift (with -D SECAPP) and puts an alias on the Desktop.
# It is the Desk's window opened on http://localhost:4747/app/: Today, Calendar, Tasks, Routine and Me, read from this Desk.
# Needs the Desk server (com.tatsuki.desk.server); the app starts it when it is not running. No permission prompt.
# Remove with: bash desk/secretary-app-setup.sh --uninstall
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/Applications/Secretary.app"
if [[ "${1:-}" == "--uninstall" ]]; then
  pkill -x Secretary 2>/dev/null || true
  rm -rf "$APP"; rm -f "$HOME/Desktop/Secretary.app"
  echo "Secretary を削除しました。"; exit 0
fi
command -v swiftc >/dev/null || { echo "swiftc が見つかりません。xcode-select --install を実行してください。"; exit 1; }

WORK="$(mktemp -d "${TMPDIR:-/tmp}/secapp.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$WORK/App.app/Contents/MacOS" "$WORK/App.app/Contents/Resources"
swiftc -O -D SECAPP -framework Cocoa -framework WebKit "$HERE/app/main.swift" -o "$WORK/App.app/Contents/MacOS/Secretary"
cat > "$WORK/App.app/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Secretary</string>
  <key>CFBundleDisplayName</key><string>Secretary</string>
  <key>CFBundleIdentifier</key><string>com.tatsuki.desk.secretaryapp</string>
  <key>CFBundleExecutable</key><string>Secretary</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSAppTransportSecurity</key><dict><key>NSAllowsLocalNetworking</key><true/></dict>
</dict></plist>
PLIST
if swift "$HERE/app/icon.swift" "$WORK/icon.png" Secretary 2>/dev/null; then
  SET="$WORK/AppIcon.iconset"; mkdir -p "$SET"
  for s in 16 32 128 256 512; do
    sips -z "$s" "$s" "$WORK/icon.png" --out "$SET/icon_${s}x${s}.png" >/dev/null
    sips -z "$((s*2))" "$((s*2))" "$WORK/icon.png" --out "$SET/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$SET" -o "$WORK/App.app/Contents/Resources/AppIcon.icns" || true
fi
codesign --force --sign - "$WORK/App.app" 2>/dev/null || true
mkdir -p "$HOME/Applications"
pkill -x Secretary 2>/dev/null || true
rm -rf "$APP"
mv "$WORK/App.app" "$APP"
ln -sfn "$APP" "$HOME/Desktop/Secretary.app"
echo "Secretary を入れました（$APP、デスクトップに別名）。"
