# Routine recovery

If a domain command conflicts, inspect the current version and the failed command's response before retrying. Reuse the same idempotency key only for an identical request. Do not rerun a historical publication with a different payload and the same key.

If a background health check fails, inspect the service logs and available volume space. Keep the last known good snapshot before restarting the storage process. Compose removal without the volume flag preserves SQLite state between runs.

A search index build interrupted by a process exit needs no manual repair: each indexed work is its own checkpoint, and the next worker pass (or the opening-time index bootstrap) continues the same `building` version. Searches keep working throughout because a building version is never consulted; they use the live tokenization path until a complete version activates. If a build must be abandoned, an administrator can call `search.index_rebuild` to delete building rows and start a fresh version on the next pass.
