"""Expose a scoped synthetic gallery with separate curatorial and pass interfaces."""
from domain import catalog, dialogue, evidence, indexing, permissions, retrieval

ROLES = {"admin", "operator", "viewer"}
CURATOR = {"admin", "operator"}
ADMIN = {"admin"}

OPERATIONS = {
    "gallery.create": (catalog.create_gallery, ADMIN),
    "gallery.work": (catalog.register, CURATOR),
    "gallery.revise": (catalog.revise, CURATOR),
    "gallery.metadata": (catalog.own_metadata, CURATOR),
    "gallery.stats": (catalog.work_state, CURATOR),
    "gallery.provenance": (catalog.inspect_catalogue, CURATOR),
    "gallery.source_check": (catalog.check_source, CURATOR),
    "search.index_status": (indexing.index_status, CURATOR),
    "search.index_rebuild": (indexing.rebuild, ADMIN),
    "consent.record": (permissions.write_grant, ADMIN),
    "consent.history": (permissions.consent_history, ADMIN),
    "pass.issue": (permissions.issue, CURATOR),
    "pass.disable": (permissions.revoke_pass, ADMIN),
    "pass.status": (permissions.status, ROLES),
    "pass.coverage": (permissions.disclosure_counts, ROLES),
    "search.query": (retrieval.explicit, ROLES),
    "search.browse": (retrieval.browse, ROLES),
    "search.scope": (retrieval.exact_scope, ROLES),
    "search.sections": (retrieval.matching_sections, ROLES),
    "dialogue.begin": (dialogue.begin, ROLES),
    "dialogue.ask": (dialogue.ask, ROLES),
    "dialogue.history": (dialogue.history, ROLES),
    "dialogue.close": (dialogue.close, ROLES),
    "dialogue.replay": (dialogue.replay, ROLES),
    "dialogue.context": (dialogue.context_state, ROLES),
    "dialogue.timeline": (dialogue.safe_timeline, ROLES),
    "evidence.issue": (evidence.issue, ROLES),
    "evidence.check": (evidence.check, ROLES),
    "evidence.metadata": (evidence.metadata, ROLES),
    "evidence.sections": (evidence.follow_up_sections, ROLES),
    "evidence.quote": (evidence.quotes, ROLES),
    "evidence.verify": (evidence.verify_packed_digest, ROLES),
    "evidence.history": (evidence.history, ROLES),
}

NO_REPLAY = {name for name in OPERATIONS if name.startswith(("pass.", "search.", "dialogue.", "evidence."))}


def worker_once(conn):
    from domain.inputs import now

    conn.execute("UPDATE visitor_passes SET disabled=1 WHERE expires_at<=? AND disabled=0", (now(conn),))
    # The curator's background pass also advances the resumable search index.
    return indexing.index_once(conn)
