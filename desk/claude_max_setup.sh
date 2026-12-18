#!/bin/bash
# Tatsuki's Desk — one time: lets the Desk's Claude calls run on the Max plan (desk/claude_max.py).
# Run it yourself in Terminal:  bash desk/claude_max_setup.sh
# Claude Code's own sign-in opens the browser; sign in with the account that has Max. Claude Code keeps the sign-in
# in its own keychain item and renews it as it is used (the Desk uses it every day), so nothing is copied or pasted.
# (2026-12-18: `claude setup-token` shows its token hidden with dots, so it could not be copied; this replaced it.)
set -e
cd "$(dirname "$0")"
CLAUDE="$(command -v claude || echo "$HOME/.local/bin/claude")"
echo "Sign in with your Max account in the browser that opens."
"$CLAUDE" auth login --claudeai
echo
python3 claude_max.py test
# the running Desk loaded its modules before this; start it again so every Claude call goes through Max
launchctl kickstart -k "gui/$(id -u)/com.tatsuki.desk.server" && echo "Desk restarted: Claude now runs on Max."
launchctl kickstart -k "gui/$(id -u)/com.tatsuki.desk.telegram" 2>/dev/null || true  # the photo bot reads meals with Claude
# (the recording server, port 8791, is left alone so a recording is never cut; it switches when it next starts)
