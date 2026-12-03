"""Background work, online consistent snapshots, and ordered audit attestations."""
from contextlib import closing
from hashlib import sha256
from importlib import import_module
import logging
import os
from pathlib import Path
import sqlite3
import threading
import time

from runtime import dispatch, storage


def attest():
    with storage.transaction() as conn:
        last = conn.execute("SELECT event,digest FROM service_attestations ORDER BY event DESC LIMIT 1").fetchone()
        cursor = last["event"] if last else 0
        digest = last["digest"] if last else "genesis"
        rows = conn.execute(
            "SELECT id,operation,role,occurred_at FROM service_events WHERE id>? ORDER BY id LIMIT 100", (cursor,),
        ).fetchall()
        for row in rows:
            digest = sha256(f"{digest}:{dispatch.canonical(row)}".encode()).hexdigest()
            conn.execute("INSERT INTO service_attestations VALUES (?,?)", (row["id"], digest))


def snapshot():
    target = storage.location().with_name("latest.snapshot")
    temporary = target.with_suffix(".staging")
    with closing(storage.connect()) as source, closing(sqlite3.connect(temporary)) as output:
        source.backup(output, pages=64)
        if output.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("Snapshot failed integrity check")
    os.replace(temporary, target)


def work():
    module = import_module("domain.commands")
    handler = getattr(module, "worker_once", None)
    if handler is None:
        with storage.transaction(write=False) as conn:
            conn.execute("SELECT max(id) FROM service_events").fetchone()
    else:
        with storage.transaction() as conn:
            handler(conn)


def bootstrap_index(path=None):
    """Rebuild the search index when the gallery opens, in the background.

    The first build does not block intake, revisions or searches: while it is
    unfinished searches use the live tokenization path. Every pass is a short
    resumable batch, so a crash mid-build simply continues on the next open.
    """
    def run():
        logger = logging.getLogger(__name__)
        failures = 0
        while True:
            try:
                with storage.transaction(path) as conn:
                    state = import_module("domain.indexing").index_once(conn)
                failures = 0
                if state["state"] == "active":
                    logger.info("search index %s is active", state["active_version"])
                    return
                if state["state"] == "waiting_for_works":
                    logger.info("search index build waits for registered works")
                    return
            except (OSError, sqlite3.Error, ValueError, RuntimeError):
                failures += 1
                logger.exception("search index build pass failed")
                if failures >= 8:
                    logger.error("search index bootstrap stopped after repeated failures")
                    return
            time.sleep(0.2)

    threading.Thread(target=run, name="search-index-bootstrap", daemon=True).start()


JOBS = {"worker": (work, 2), "audit": (attest, 3), "storage": (snapshot, 15)}


def heartbeat(name):
    return storage.location().with_name(f".{name}.health")


def monitor(name):
    job, interval = JOBS[name]
    while True:
        try:
            job()
            health = heartbeat(name)
            temporary = health.with_suffix(".staging")
            temporary.touch()
            os.replace(temporary, health)
        except (OSError, sqlite3.Error, ValueError, RuntimeError):
            logging.getLogger(__name__).exception("Background operation failed")
        time.sleep(interval)


def healthy(name):
    try:
        return time.time() - heartbeat(name).stat().st_mtime < 45
    except OSError:
        return False
