#!/bin/bash
# Tatsuki's Desk — one time: lets the Desk's Claude calls run on the Max plan (desk/claude_max.py).
# Run it yourself in Terminal:  bash desk/claude_max_setup.sh
# 1) Claude Code opens the browser; sign in with the account that has Max. It prints a long-lived token.
# 2) Paste that token when asked. It goes into the macOS keychain (service tatsuki-desk-claude, account oauth)
#    and nowhere else: not in a file, not in a log, not on the screen.
set -e
cd "$(dirname "$0")"
CLAUDE="$(command -v claude || echo "$HOME/.local/bin/claude")"
echo "Step 1: sign in with your Max account in the browser that opens."
"$CLAUDE" setup-token
echo
echo "Step 2: copy the token printed above (it starts with sk-ant-oat), then paste it here twice (macOS asks again to check)."
security add-generic-password -U -s tatsuki-desk-claude -a oauth -w
echo
python3 claude_max.py status
python3 claude_max.py test
# the running Desk loaded its modules before this; start it again so every Claude call goes through Max
launchctl kickstart -k "gui/$(id -u)/com.tatsuki.desk.server" && echo "Desk restarted: Claude now runs on Max."
launchctl kickstart -k "gui/$(id -u)/com.tatsuki.desk.telegram" 2>/dev/null || true  # the photo bot reads meals with Claude
# (the recording server, port 8791, is left alone so a recording is never cut; it switches when it next starts)
