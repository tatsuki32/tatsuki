#!/bin/bash
# FocusBlock を新しくして、rules.json の固定スケジュールを入れる（Mac のパスワードが要る）
set -euo pipefail
if [ "$EUID" -ne 0 ]; then exec sudo bash "$0" "$@"; fi
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="/Library/Application Support/FocusBlock"
PLIST="/Library/LaunchDaemons/com.focusblock.daemon.plist"
install -m 755 "$SRC/daemon.py" "$DEST/daemon.py"
install -m 644 "$SRC/ui.html" "$DEST/ui.html"
chown -R root:wheel "$DEST"
launchctl bootout system "$PLIST" 2>/dev/null || true
sleep 1
/usr/bin/python3 "$DEST/daemon.py" --apply-rules "$SRC/rules.json"
launchctl bootstrap system "$PLIST"
echo "Done. FocusBlock restarted with the locked rules."
