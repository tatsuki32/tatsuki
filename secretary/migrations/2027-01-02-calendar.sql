-- The Calendar's own store (secretary/src/cal.js): events, and what he changed on top of them. Never purged. Safe to run again.
CREATE TABLE IF NOT EXISTS cal_rows (id TEXT PRIMARY KEY, src TEXT NOT NULL, body TEXT NOT NULL, up INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS cal_over (k TEXT PRIMARY KEY, body TEXT NOT NULL, up INTEGER NOT NULL);
