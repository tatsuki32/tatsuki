-- AI Secretary (secretary/src/worker.js). Calls and their words are deleted after a day, the outbox after 30 days.
CREATE TABLE IF NOT EXISTS calls (id TEXT PRIMARY KEY, origin TEXT NOT NULL, state TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',
  answer TEXT NOT NULL DEFAULT '', delivered INTEGER NOT NULL DEFAULT 0, at INTEGER NOT NULL,
  ctx TEXT NOT NULL DEFAULT '', task TEXT NOT NULL DEFAULT '', acts TEXT NOT NULL DEFAULT '{}',
  summary TEXT NOT NULL DEFAULT '', minutes TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS turns (call TEXT NOT NULL, n INTEGER NOT NULL, role TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'say',
  body TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY (call, n));
CREATE TABLE IF NOT EXISTS subs (endpoint TEXT PRIMARY KEY, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL, at INTEGER NOT NULL);
-- The chat (secretary/src/chat.js). Nothing here is ever purged: his messages and every record stay.
-- mac=0 means the Mac has not taken this version yet. Safe to run again.
CREATE TABLE IF NOT EXISTS chat_msgs (id TEXT PRIMARY KEY, ch TEXT NOT NULL, role TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',
  photo INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT 'done', data TEXT NOT NULL DEFAULT '{}', tz INTEGER NOT NULL DEFAULT 0,
  tries INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL DEFAULT 0, at INTEGER NOT NULL, up INTEGER NOT NULL, mac INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS chat_msgs_at ON chat_msgs (at);
CREATE INDEX IF NOT EXISTS chat_msgs_up ON chat_msgs (up);
CREATE INDEX IF NOT EXISTS chat_msgs_mac ON chat_msgs (up) WHERE mac=0;
CREATE INDEX IF NOT EXISTS chat_msgs_open ON chat_msgs (at) WHERE state IN ('new','thinking','waiting');
CREATE TABLE IF NOT EXISTS chat_photos (id TEXT PRIMARY KEY, mime TEXT NOT NULL, data TEXT NOT NULL, at INTEGER NOT NULL, mac INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS chat_recs (id TEXT PRIMARY KEY, kind TEXT NOT NULL, date TEXT NOT NULL, body TEXT NOT NULL, msg TEXT NOT NULL DEFAULT '',
  deleted INTEGER NOT NULL DEFAULT 0, at INTEGER NOT NULL, up INTEGER NOT NULL, mac INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS chat_recs_day ON chat_recs (date, kind);
CREATE INDEX IF NOT EXISTS chat_recs_mac ON chat_recs (up) WHERE mac=0;
CREATE TABLE IF NOT EXISTS chat_jobs (id TEXT PRIMARY KEY, kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, state TEXT NOT NULL,
  msg TEXT NOT NULL DEFAULT '', at INTEGER NOT NULL, up INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS chat_jobs_state ON chat_jobs (state, at);
-- The Calendar's own store (secretary/src/cal.js): events, and what he changed on top of them. Never purged. Safe to run again.
CREATE TABLE IF NOT EXISTS cal_rows (id TEXT PRIMARY KEY, src TEXT NOT NULL, body TEXT NOT NULL, up INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS cal_over (k TEXT PRIMARY KEY, body TEXT NOT NULL, up INTEGER NOT NULL);
