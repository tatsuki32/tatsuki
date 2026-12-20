-- Rhizome Box tables (Cloudflare D1). Safe to run again: everything is IF NOT EXISTS.
-- npx wrangler d1 execute rhizomebox --remote --file schema.sql

-- One row per page. lines = the page as a JSON array of strings (line 0 is the title).
-- links, image, images, web, descr, css are worked out from lines on every save (notation.js derive).
CREATE TABLE IF NOT EXISTS pages (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  lines TEXT NOT NULL,
  pub INTEGER NOT NULL DEFAULT 0,
  pin INTEGER NOT NULL DEFAULT 0,
  created INTEGER NOT NULL,
  updated INTEGER NOT NULL,
  rev INTEGER NOT NULL DEFAULT 1,
  deleted INTEGER NOT NULL DEFAULT 0,
  links TEXT NOT NULL DEFAULT '[]',
  image TEXT NOT NULL DEFAULT '',
  images TEXT NOT NULL DEFAULT '[]',
  web TEXT NOT NULL DEFAULT '[]',
  descr TEXT NOT NULL DEFAULT '',
  css TEXT NOT NULL DEFAULT '',
  project TEXT NOT NULL DEFAULT '',
  share TEXT NOT NULL DEFAULT ''
);
-- share: the secret part of a link-only page's address /s/<share> (32 hex). '' = no link. Only while pub = 0 (2026-12-04).
-- An older database gets the column from migrations/2026-12-04-share.sql first.
-- project: '' = the owner's own notebook; 'ai' = what Claude wrote (2026-12-03). A title is unique inside its project.
-- An older database gets the column from migrations/2026-12-03-projects.sql first.
CREATE UNIQUE INDEX IF NOT EXISTS pages_ptitle ON pages (project, title COLLATE NOCASE) WHERE deleted = 0;
CREATE INDEX IF NOT EXISTS pages_pub ON pages (pub, deleted);
CREATE INDEX IF NOT EXISTS pages_share ON pages (share) WHERE share != '';

-- Earlier versions of a page: at most one every 5 minutes, the newest 100 kept.
CREATE TABLE IF NOT EXISTS versions (
  page TEXT NOT NULL,
  rev INTEGER NOT NULL,
  lines TEXT NOT NULL,
  at INTEGER NOT NULL,
  PRIMARY KEY (page, rev)
);

-- Sign-in: a 6-digit code mailed to the owner, then a session cookie. Only hashes are stored.
CREATE TABLE IF NOT EXISTS codes (
  hash TEXT PRIMARY KEY,
  expires INTEGER NOT NULL,
  tries INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sessions (
  hash TEXT PRIMARY KEY,
  created INTEGER NOT NULL,
  expires INTEGER NOT NULL
);
-- Limits on asking for and trying codes: one counter row per visitor (a salted hash, gone after a day).
-- (The table "throttle" from before 2026-11-24 is no longer used.)
CREATE TABLE IF NOT EXISTS limits (
  key TEXT PRIMARY KEY,
  start INTEGER NOT NULL,
  n INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS limits_start ON limits (start);

-- Titles and thumbnails of outside links, fetched once and kept 30 days.
CREATE TABLE IF NOT EXISTS linkmeta (
  url TEXT PRIMARY KEY,
  title TEXT NOT NULL DEFAULT '',
  image TEXT NOT NULL DEFAULT '',
  site TEXT NOT NULL DEFAULT '',
  fetched INTEGER NOT NULL,
  ok INTEGER NOT NULL DEFAULT 1
);

-- Files added to pages: pictures, PDFs, anything (the files themselves are in R2).
CREATE TABLE IF NOT EXISTS files (
  name TEXT PRIMARY KEY,
  type TEXT NOT NULL,
  size INTEGER NOT NULL,
  created INTEGER NOT NULL
);

-- The name a file had on the owner's device (shown in Storage, used for downloads).
CREATE TABLE IF NOT EXISTS fileinfo (
  name TEXT PRIMARY KEY,
  orig TEXT NOT NULL DEFAULT ''
);
-- Uploads under way: their room is held until they finish or are dropped.
CREATE TABLE IF NOT EXISTS uploads (
  name TEXT PRIMARY KEY,
  orig TEXT NOT NULL DEFAULT '',
  size INTEGER NOT NULL,
  upload TEXT NOT NULL DEFAULT '',
  created INTEGER NOT NULL
);

-- Pages the Scrapbox import door made (2026-12-21). Its undo deletes only these, and only while still at rev 1.
CREATE TABLE IF NOT EXISTS imports (id TEXT PRIMARY KEY, at INTEGER NOT NULL);
