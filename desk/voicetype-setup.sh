#!/bin/bash
# Voice Type: hold F5 in any app, talk, let go, and the words are typed where the cursor is (desk/app/voicetype.swift).
#   bash desk/voicetype-setup.sh            build what is missing and start it at login
#   bash desk/voicetype-setup.sh --rebuild  build the app again (macOS asks for Microphone and Accessibility once more)
#   bash desk/voicetype-setup.sh --uninstall
# It needs whisper.cpp's whisper-server next to whisper-cli (desk/transcribe/engine); it is built here when missing,
# the same way desk/transcribe/setup.sh builds whisper-cli (that script must have run once for the model).
set -euo pipefail
cd "$(dirname "$0")"
DESK="$(pwd)"
APP="$HOME/Applications/TatsukiVoiceType.app"
LABEL=com.tatsuki.desk.voicetype
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

if [ "${1:-}" = "--help" ]; then sed -n 2,7p "$0"; exit 0; fi
if [ "${1:-}" = "--uninstall" ]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  pkill -x TatsukiVoiceType 2>/dev/null || true
  rm -f "$PLIST"; rm -rf "$APP"; echo "Voice Type を削除しました。"; exit 0
fi
command -v swiftc >/dev/null || { echo "swiftc が見つかりません。xcode-select --install を実行してください。"; exit 1; }

# the engine with the model: this checkout's, or the Mac's main one (~/TatsukiDesk)
ENGINE="$DESK/transcribe/engine"
[ -f "$ENGINE/models/ggml-large-v3-turbo.bin" ] || ENGINE="$HOME/TatsukiDesk/desk/transcribe/engine"
[ -f "$ENGINE/models/ggml-large-v3-turbo.bin" ] || { echo "whisper のモデルがありません。先に bash desk/transcribe/setup.sh を1回実行してください。"; exit 1; }

if [ ! -x "$ENGINE/whisper-server" ]; then
  echo "whisper-server を作ります（数分）…"
  WORK="$(mktemp -d "${TMPDIR:-/tmp}/wserver.XXXXXX")"
  python3 -m venv "$WORK/env"
  "$WORK/env/bin/pip" install -q --disable-pip-version-check cmake
  curl -fsL --retry 5 -o "$WORK/src.tar.gz" https://github.com/ggml-org/whisper.cpp/archive/refs/tags/v1.9.5.tar.gz
  mkdir -p "$WORK/src" && tar xzf "$WORK/src.tar.gz" -C "$WORK/src" --strip-components=1
  "$WORK/env/bin/cmake" -S "$WORK/src" -B "$WORK/src/build" -DCMAKE_BUILD_TYPE=Release -DGGML_METAL=ON \
    -DGGML_METAL_EMBED_LIBRARY=ON -DBUILD_SHARED_LIBS=OFF -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_EXAMPLES=ON >/dev/null
  "$WORK/env/bin/cmake" --build "$WORK/src/build" -j 4 --target whisper-server >/dev/null
  cp "$WORK/src/build/bin/whisper-server" "$ENGINE/whisper-server"
  rm -rf "$WORK"
fi

# building again drops macOS's permissions, so only when missing (or asked)
if [ "${1:-}" = "--rebuild" ] || [ ! -x "$APP/Contents/MacOS/TatsukiVoiceType" ]; then
  pkill -x TatsukiVoiceType 2>/dev/null || true
  mkdir -p "$APP/Contents/MacOS"
  swiftc -O -framework Cocoa -framework Carbon -framework AVFoundation app/voicetype.swift -o "$APP/Contents/MacOS/TatsukiVoiceType"
  cp app/voicetype-info.plist "$APP/Contents/Info.plist"
  codesign -f -s - -i "$LABEL" "$APP"
  echo "作りました：$APP"
fi

mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>/usr/bin/open</string><string>-a</string><string>$APP</string><string>--args</string><string>--engine</string><string>$ENGINE</string></array>
  <key>RunAtLoad</key><true/>
  <key>LimitLoadToSessionType</key><string>Aqua</string>
</dict></plist>
P
pkill -x TatsukiVoiceType 2>/dev/null || true
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Voice Type を起動しました。メニューバーの 🎙。F5 を押したまま話して離すと、カーソルに文字が入ります。"
echo "初回だけ：マイクとアクセシビリティ（システム設定 → プライバシーとセキュリティ）で TatsukiVoiceType を許可してください。"
echo "Mac 標準の音声入力のショートカットが F5 なら、システム設定 → キーボード → 音声入力 で別のキーかオフに。"
