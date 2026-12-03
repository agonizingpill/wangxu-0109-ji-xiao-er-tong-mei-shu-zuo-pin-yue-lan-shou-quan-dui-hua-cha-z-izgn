"""Compose attributed part-level answers and expose only still-authorized citation packets."""
import json

from runtime.errors import BusinessError

from domain import dialogue, permissions, retrieval
from domain.inputs import code, digest, integer, serial

SECTION_NAMES = {
    "invented_title": "作品题名",
    "display_summary": "展集简述",
    "technique": "制作方式",
    "motif": "图案主题",
}


def answer_sections(conn, identity, moment, focus, selected):
    all_parts = []
    for scope in selected:
        allowed = set(retrieval.allowed_fields(scope["level"]))
        sections = list(dict.fromkeys(["invented_title", *(part for part in focus if part in allowed)]))
        if len(sections) == 1:
            sections.append("display_summary")
        for name in sections:
            part = retrieval.section(conn, identity, moment, scope["work"], name)
            evidence = {"edition": part["work_revision"], "permission_revision": part["grant_revision"]}
            if "source_ref" in part:
                evidence["citation"] = {"ref": part["source_ref"], "section": name}
            all_parts.append({"work": scope["work"], "kind": SECTION_NAMES[name], "excerpt": part["value"],
                              "evidence": evidence})
    return all_parts


def record(conn, key):
    line = conn.execute("SELECT * FROM evidence_packets WHERE code=?", (key,)).fetchone()
    if not line:
        raise permissions.deny()
    data = dict(line)
    data["bundle"] = json.loads(data["bundle"])
    return data


def issue(conn, body, _role):
    session, identity, moment = dialogue.identify(conn, body)
    number = integer(body, "turn", 1, 100)
    key = code(body, "packet")
    selected = dialogue.turn(conn, session["code"], number)
    allowed = permissions.visible_scope(conn, identity, moment)
    if not selected["selected"] or not retrieval.restricted_replay(conn, selected["selected"], allowed):
        raise permissions.deny()
    if any(row["level"] != "citations" for row in selected["selected"]):
        raise BusinessError("The viewing pass does not authorize source citations for all answers", 403, code="citations_forbidden")
    snippets = answer_sections(conn, identity, moment, selected["focus"], selected["selected"])
    chain = [{"kind": snippet["kind"], "reference": snippet["evidence"]["citation"]}
             for snippet in snippets]
    bundle = {"supports": selected["selected"], "attestations": chain, "answer_digest": digest(snippets)}
    value = digest(bundle)
    conn.execute(
        "INSERT INTO evidence_packets VALUES (?,?,?,?,?,?,?)",
        (key, session["code"], number, identity["code"], serial(bundle), value, moment),
    )
    return {"packet": key, "status": "current", "answer_digest": bundle["answer_digest"], "citation_count": len(chain)}


def check(conn, body, _role):
    identity, moment = permissions.authenticate(conn, body)
    stored = record(conn, code(body, "packet"))
    if stored["pass_code"] != identity["code"]:
        raise permissions.deny()
    session = conn.execute("SELECT closed FROM gallery_dialogues WHERE code=?", (stored["dialogue"],)).fetchone()
    if session is None or session["closed"]:
        raise permissions.deny()
    detail = stored["bundle"]
    if digest(detail) != stored["digest"]:
        raise BusinessError("Citation integrity check failed", code="evidence_integrity")
    live = permissions.visible_scope(conn, identity, moment)
    if not retrieval.restricted_replay(conn, detail["supports"], live):
        return {"packet": stored["code"], "status": "scope_changed", "citations": []}
    selected = dialogue.turn(conn, stored["dialogue"], stored["turn_no"])
    answer = answer_sections(conn, identity, moment, selected["focus"], selected["selected"])
    if digest(answer) != detail["answer_digest"]:
        raise BusinessError("Attributed answers no longer match the packet", code="evidence_integrity")
    return {"packet": stored["code"], "status": "current", "citations": detail["attestations"],
            "answer_digest": detail["answer_digest"]}


def metadata(conn, body, role):
    verified = check(conn, body, role)
    if verified["status"] != "current":
        return {"packet": verified["packet"], "status": verified["status"], "citation_count": 0}
    return {"packet": verified["packet"], "status": "current", "citation_count": len(verified["citations"]),
            "answer_digest": verified["answer_digest"]}


def follow_up_sections(conn, body, _role):
    identity, moment = permissions.authenticate(conn, body)
    chosen = code(body, "work")
    present = permissions.visible_scope(conn, identity, moment).get(chosen)
    if not present:
        raise permissions.deny()
    return {"available_topics": [SECTION_NAMES[part] for part in retrieval.allowed_fields(present["level"])],
            "source_enabled": present["level"] == "citations"}


def quotes(conn, body, _role):
    identity, moment = permissions.authenticate(conn, body)
    target = code(body, "work")
    request = body.get("sections")
    if not isinstance(request, list) or not 1 <= len(request) <= 4:
        raise BusinessError("Provide one to four exact exhibit sections", 422, code="input")
    if any(not isinstance(item, str) or item not in SECTION_NAMES for item in request):
        raise BusinessError("Unknown caption evidence section", 422, code="input")
    available = permissions.visible_scope(conn, identity, moment).get(target)
    if not available or any(name not in retrieval.allowed_fields(available["level"]) for name in request):
        raise permissions.deny()
    excerpts = []
    for name in dict.fromkeys(request):
        item = retrieval.section(conn, identity, moment, target, name)
        excerpts.append({"section": name, "excerpt": item["value"], "source_ref": item.get("source_ref")})
    return {"work": target, "sections": excerpts}


def verify_packed_digest(conn, body, role):
    value = body.get("answer_digest")
    if not isinstance(value, str) or len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
        raise BusinessError("The citation checksum must be a lowercase hash", 422, code="input")
    checked = check(conn, body, role)
    if checked["status"] != "current":
        return {"packet": checked["packet"], "status": checked["status"], "verified": False}
    return {"packet": checked["packet"], "status": "current",
            "verified": value == checked["answer_digest"]}


def history(conn, body, role):
    current, _, _ = dialogue.identify(conn, body)
    rows = conn.execute(
        "SELECT code,turn_no FROM evidence_packets WHERE dialogue=? ORDER BY turn_no", (current["code"],),
    )
    reviewed = []
    for item in rows:
        checked = metadata(conn, {**body, "packet": item["code"]}, role)
        reviewed.append({**checked, "turn": item["turn_no"]})
    return {"dialogue": current["code"], "evidence_packets": reviewed}
