#!/bin/bash
# AI Secretary, the iPhone side (secretary/): one time on the Mac.
#   1. the D1 database "tatsuki-secretary" and its tables
#   2. a VAPID key pair for the push (public key into wrangler.toml, private key as the Worker secret VAPID_JWK)
#   3. a passphrase: the Worker secret SYNC_KEY and the keychain item tatsuki-desk-secretary (account "sync")
#   4. npx wrangler deploy -> https://secretary.tany.im
#   5. desk/data/secretary/config.json {"url": ...} so the Desk relays calls
# Then: Desk -> Secretary -> "Use on iPhone" copies the one-time link (the passphrase rides in its # part).
set -euo pipefail
cd "$(dirname "$0")/.."
DIR=secretary
URL="https://secretary.tany.im"

if grep -q 'database_id = "FILLED_BY_SETUP"' "$DIR/wrangler.toml"; then
  out=$(cd "$DIR" && npx wrangler d1 create tatsuki-secretary 2>&1) || { echo "$out"; exit 1; }
  id=$(echo "$out" | grep -oE '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}' | head -1)
  [ -n "$id" ] || { echo "$out"; echo "Could not read the database id"; exit 1; }
  sed -i '' "s/database_id = \"FILLED_BY_SETUP\"/database_id = \"$id\"/" "$DIR/wrangler.toml"
fi
(cd "$DIR" && npx wrangler d1 execute tatsuki-secretary --remote --file schema.sql)

if grep -q 'VAPID_PUBLIC = "FILLED_BY_SETUP"' "$DIR/wrangler.toml"; then
  keys=$(node -e '
    (async()=>{const kp=await crypto.subtle.generateKey({name:"ECDSA",namedCurve:"P-256"},true,["sign"]);
     const raw=Buffer.from(await crypto.subtle.exportKey("raw",kp.publicKey)).toString("base64url");
     const jwk=JSON.stringify(await crypto.subtle.exportKey("jwk",kp.privateKey));console.log(raw+"\n"+jwk)})()')
  pub=$(echo "$keys" | sed -n 1p)
  echo "$keys" | sed -n 2p | (cd "$DIR" && npx wrangler secret put VAPID_JWK)
  sed -i '' "s/VAPID_PUBLIC = \"FILLED_BY_SETUP\"/VAPID_PUBLIC = \"$pub\"/" "$DIR/wrangler.toml"
fi

if ! security find-generic-password -s tatsuki-desk-secretary -a sync -w >/dev/null 2>&1; then
  pass=$(openssl rand -hex 24)
  security add-generic-password -s tatsuki-desk-secretary -a sync -w "$pass" -T /usr/bin/security
  echo "$pass" | (cd "$DIR" && npx wrangler secret put SYNC_KEY)
fi

(cd "$DIR" && npx wrangler deploy)
mkdir -p desk/data/secretary
printf '{"url": "%s"}\n' "$URL" > desk/data/secretary/config.json
echo "Done. In the Desk: Secretary -> Use on iPhone, open the link on the iPhone, then Share -> Add to Home Screen."
