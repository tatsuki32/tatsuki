-- AI Secretary relay (secretary/src/worker.js). Only the words of a call going on; rows older than a day are deleted.
CREATE TABLE IF NOT EXISTS calls (id TEXT PRIMARY KEY, origin TEXT NOT NULL, state TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',
  answer TEXT NOT NULL DEFAULT '', delivered INTEGER NOT NULL DEFAULT 0, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS turns (call TEXT NOT NULL, n INTEGER NOT NULL, role TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'say',
  body TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY (call, n));
CREATE TABLE IF NOT EXISTS subs (endpoint TEXT PRIMARY KEY, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
