#!/bin/bash
# One-time: the key for moving the Scrapbox pages into Rhizome Box (desk/scrapbox_import.py).
# It goes to the macOS keychain (tatsuki-desk-rhizomebox-import) and to the Worker as the secret IMPORT_KEY.
# The key is never printed or written to a file. Deploy the Worker first so it knows /_/api/desk/import.
# When the move is over: npx wrangler secret delete IMPORT_KEY (the door shuts).
set -euo pipefail
cd "$(dirname "$0")/../rhizomebox"
KEY=$(openssl rand -hex 32)
security add-generic-password -U -s tatsuki-desk-rhizomebox-import -a desk -w "$KEY"
printf %s "$KEY" | npx wrangler secret put IMPORT_KEY
echo "Done. Next: python3 desk/scrapbox_import.py plan"
