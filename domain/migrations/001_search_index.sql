-- Resumable lexical search index. A version is built incrementally; entries are
-- the restart checkpoints. Only one version may be active at a time and a
-- building version never serves searches until it is promoted atomically.
CREATE TABLE IF NOT EXISTS search_index_versions(
    version INTEGER PRIMARY KEY AUTOINCREMENT,
    state TEXT NOT NULL CHECK(state IN ('building','active','superseded')),
    created_at INTEGER NOT NULL,
    activated_at INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS search_index_one_active
    ON search_index_versions(state) WHERE state='active';
CREATE TABLE IF NOT EXISTS search_index_entries(
    version INTEGER NOT NULL REFERENCES search_index_versions(version),
    work TEXT NOT NULL,
    work_revision INTEGER NOT NULL,
    vectors TEXT NOT NULL,
    PRIMARY KEY(version, work)
);
