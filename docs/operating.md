# Service operation

Run `python3 -m app demo` from the project directory for the deterministic example. It uses a disposable store. Use `python3 -m app --database ./data/local.sqlite3 seed` to install the sample records into a store that will survive process exits.

`python3 -m app commands --role operator` lists the available local commands. To submit one, pass its name and a JSON object to `python3 -m app call`. The command writes JSON to standard output. Input errors write a structured error to standard error and exit with status 2.

When the API opens, it starts a background rebuild of the lexical search index alongside the seeded catalogue. The first build does not block intake, revisions or queries; until it finishes, queries tokenize on demand with the same scoring. The worker monitor then keeps the index current in resumable batches. Inspect progress with `search.index_status` (operator) and force a fresh build with `search.index_rebuild` (admin).

Compose exposes only the gateway on loopback. The application, worker, snapshot process and audit process use the same SQLite volume. For a persistent local setup, set a unique secret and passwords before first exposing the gateway to a shared host.
