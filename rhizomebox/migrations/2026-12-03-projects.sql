-- Projects (2026-12-03): every page so far belongs to the owner's own notebook (project ''),
-- and a title is unique inside its project. Run once, before schema.sql:
-- npx wrangler d1 execute rhizomebox --remote --file migrations/2026-12-03-projects.sql
ALTER TABLE pages ADD COLUMN project TEXT NOT NULL DEFAULT '';
DROP INDEX IF EXISTS pages_title;
CREATE UNIQUE INDEX IF NOT EXISTS pages_ptitle ON pages (project, title COLLATE NOCASE) WHERE deleted = 0;
