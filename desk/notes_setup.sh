#!/bin/bash
# One-time: the key that lets the Desk Reader read and write one Rhizome Box page beside a book (desk/reader_notes.py).
# It goes to the macOS keychain (tatsuki-desk-rhizomebox-notes) and to the Worker as the secret NOTES_KEY.
# The key is never printed or written to a file. Run the Worker deploy first so it knows /_/api/desk/note.
set -euo pipefail
cd "$(dirname "$0")/../rhizomebox"
KEY=$(openssl rand -hex 32)
security add-generic-password -U -s tatsuki-desk-rhizomebox-notes -a desk -w "$KEY"
printf %s "$KEY" | npx wrangler secret put NOTES_KEY
echo "Done. Open a book in the Desk Reader, then the Rhizome Box tab on the right."
