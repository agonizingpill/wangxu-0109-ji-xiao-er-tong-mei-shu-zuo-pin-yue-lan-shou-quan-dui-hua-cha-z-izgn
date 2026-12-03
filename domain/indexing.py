"""Build the resumable lexical index that searches read from.

A version is constructed in small batches. Each finished work is its own
checkpoint, so an interrupted build resumes on the next background pass. A
building version is never exposed to searches: it becomes the single active
version in one statement only after it covers the current edition of every work
that was registered before the switch. If a work drifts while a build runs, the
build re-indexes that work instead of activating a stale view.
"""
from collections import Counter
import json

from domain import catalog
from domain.inputs import now, serial
from domain.lexis import PRIVATE_FIELDS, PUBLIC_FIELDS, vector

# Keep one background pass short so the writer never holds the catalog long.
BATCH_LIMIT = 25


def status_row(conn):
    row = conn.execute("SELECT * FROM search_index_versions ORDER BY version DESC LIMIT 1").fetchone()
    return dict(row) if row is not None else None


def _create_building(conn, moment):
    cursor = conn.execute(
        "INSERT INTO search_index_versions(state,created_at) VALUES('building',?)", (moment,),
    )
    return cursor.lastrowid


def _entry_vectors(conn, work_key, revision):
    edition = catalog.edition(conn, work_key, revision)
    content = {field: edition[field] for field in (*PUBLIC_FIELDS, *PRIVATE_FIELDS)}
    content["labels"] = " ".join(edition["structure_labels"])
    return {field: vector(text) for field, text in content.items()}


def _index_batch(conn, version):
    rows = conn.execute(
        "SELECT w.code AS code,w.revision AS revision FROM catalog_works w "
        "LEFT JOIN search_index_entries e ON e.version=? AND e.work=w.code "
        "WHERE e.work IS NULL OR e.work_revision<>w.revision LIMIT ?",
        (version, BATCH_LIMIT),
    ).fetchall()
    for row in rows:
        vectors = _entry_vectors(conn, row["code"], row["revision"])
        conn.execute(
            "INSERT INTO search_index_entries VALUES(?,?,?,?) "
            "ON CONFLICT(version,work) DO UPDATE SET work_revision=excluded.work_revision,"
            "vectors=excluded.vectors",
            (version, row["code"], row["revision"], serial(vectors)),
        )
    return len(rows)


def _is_complete(conn, version):
    missing = conn.execute(
        "SELECT 1 FROM catalog_works w LEFT JOIN search_index_entries e "
        "ON e.version=? AND e.work=w.code AND e.work_revision=w.revision "
        "WHERE e.work IS NULL LIMIT 1", (version,),
    ).fetchone()
    return missing is None


def _activate(conn, version, moment):
    conn.execute("UPDATE search_index_versions SET state='superseded' WHERE state='active'")
    conn.execute(
        "UPDATE search_index_versions SET state='active',activated_at=? WHERE version=?",
        (moment, version),
    )


def index_once(conn):
    """Advance one build by a single batch, creating or promoting versions."""
    moment = now(conn)
    current = status_row(conn)
    work_total = conn.execute("SELECT count(*) FROM catalog_works").fetchone()[0]
    if current is None or current["state"] == "superseded":
        if work_total == 0:
            return {"active_version": None, "building_version": None, "indexed_works": 0,
                    "registered_works": 0, "state": "waiting_for_works"}
        version = _create_building(conn, moment)
    elif current["state"] == "active":
        drift = conn.execute(
            "SELECT 1 FROM catalog_works w LEFT JOIN search_index_entries e "
            "ON e.version=? AND e.work=w.code AND e.work_revision=w.revision "
            "WHERE e.work IS NULL LIMIT 1", (current["version"],),
        ).fetchone()
        if drift is None:
            return {"active_version": current["version"], "building_version": None,
                    "indexed_works": work_total, "registered_works": work_total, "state": "active"}
        version = _create_building(conn, moment)
    else:
        version = current["version"]
    _index_batch(conn, version)
    indexed = conn.execute(
        "SELECT count(*) FROM search_index_entries WHERE version=?", (version,),
    ).fetchone()[0]
    if work_total > 0 and indexed >= work_total and _is_complete(conn, version):
        _activate(conn, version, moment)
        state = "active"
    else:
        state = "building"
    return {"active_version": active_version(conn), "building_version": None if state == "active" else version,
            "indexed_works": indexed, "registered_works": work_total, "state": state}


def active_version(conn):
    row = conn.execute(
        "SELECT version FROM search_index_versions WHERE state='active' LIMIT 1",
    ).fetchone()
    return row["version"] if row else None


def load_active_model(conn, allowed):
    """Reconstruct the same entry structure make_index returns, or None.

    None means the active index cannot cover every work the pass currently
    sees; the caller falls back to the live tokenization path so a search never
    silently misses hits. Permission filtering still happens afterwards, which
    is why the stored vectors keep sections the pass may not be allowed to see.
    """
    version = active_version(conn)
    if version is None or not allowed:
        return None
    entries = {}
    for key, consent in allowed.items():
        row = conn.execute(
            "SELECT vectors FROM search_index_entries WHERE version=? AND work=? AND work_revision=?",
            (version, key, consent["work_revision"]),
        ).fetchone()
        if row is None:
            return None
        vectors = {field: Counter(stored) for field, stored in json.loads(row["vectors"]).items()}
        entries[key] = {"consent": consent, "vectors": vectors}
    return entries


def index_status(conn, body, _role):
    current = status_row(conn)
    active = active_version(conn)
    building = current["version"] if current and current["state"] == "building" else None
    registered = conn.execute("SELECT count(*) FROM catalog_works").fetchone()[0]
    indexed = conn.execute(
        "SELECT count(*) FROM search_index_entries WHERE version=?",
        (building or active or 0,),
    ).fetchone()[0] if (building or active) else 0
    return {"active_version": active, "building_version": building,
            "indexed_works": indexed, "registered_works": registered,
            "state": current["state"] if current else "waiting_for_works"}


def rebuild(conn, body, _role):
    """Discard non-active index versions and start a fresh build next pass."""
    conn.execute("DELETE FROM search_index_entries WHERE version IN "
                 "(SELECT version FROM search_index_versions WHERE state='building')")
    conn.execute("DELETE FROM search_index_versions WHERE state='building'")
    return index_once(conn)
