#!/bin/bash
# Puts the Secretary's Chat tab online. Run by hand, once: bash desk/secretary_chat_setup.sh
#   1. the chat's tables in D1 (safe to run again)   2. npx wrangler deploy -> https://secretary.tany.im
set -e
cd "$(dirname "$0")/../secretary"
npx wrangler d1 execute tatsuki-secretary --remote --file migrations/2027-01-01-chat.sql
npx wrangler deploy
echo "Done. Open the Secretary on your phone: the Chat tab is there. This Mac sends the older records up within a few minutes."
