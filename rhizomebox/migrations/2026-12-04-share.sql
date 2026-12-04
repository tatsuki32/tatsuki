-- Link only (2026-12-04): a private page can have a secret link /s/<share>. Run once, BEFORE deploying the Worker:
-- npx wrangler d1 execute rhizomebox --remote --file migrations/2026-12-04-share.sql
ALTER TABLE pages ADD COLUMN share TEXT NOT NULL DEFAULT '';
CREATE INDEX IF NOT EXISTS pages_share ON pages (share) WHERE share != '';
