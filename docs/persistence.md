# Persistent state

SQLite uses WAL and foreign keys. Each successful command writes one runtime event inside the same transaction as its domain changes. The audit process appends a deterministic digest to its ordered event chain without storing request bodies.

The storage process creates a consistent SQLite backup and checks its integrity before atomically replacing `latest.snapshot`. Copy it outside the active volume before removing the volume. Restore to a separate database while the service is stopped, open the copy and run `PRAGMA integrity_check` before switching the configured path.

Schema initialization applies the root domain schema once. Ordered migration files are named by their intended application order and are applied under a write lock.

The lexical search index lives in `search_index_versions` and `search_index_entries`. A version moves from `building` to `active` only in one transaction after every registered work has an entry for its current edition; the previous active version becomes `superseded`. A partial unique index guarantees that at most one version is active. Entries are the restart checkpoints: a background pass skips works already indexed at the current revision and only fills the gaps, so an interrupted build resumes rather than restarts. Building rows never serve searches.
