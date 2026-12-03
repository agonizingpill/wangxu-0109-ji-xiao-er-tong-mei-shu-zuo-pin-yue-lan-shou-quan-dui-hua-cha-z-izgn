"""Maintain pass-bound conversations that never replay citations after a scope change."""
import json
from re import search

from runtime.errors import BusinessError

from domain import permissions, retrieval
from domain.inputs import anonymous, code, integer, now as clock, serial

TOPICS = {
    "technique": r"技法|怎么做|用了什么|材料|method|technique",
    "motif": r"图案|主题|画了|motif|theme",
    "display_summary": r"介绍|说明|简述|summary|describe",
}
FOLLOWUPS = r"^(那|它|还|那么|技法呢|主题呢|what about|and |it )"


def identify(conn, body):
    credential, moment = permissions.authenticate(conn, body)
    key = code(body, "dialogue")
    record = conn.execute("SELECT * FROM gallery_dialogues WHERE code=?", (key,)).fetchone()
    if record is None or record["pass_code"] != credential["code"] or record["closed"]:
        raise permissions.deny()
    return dict(record), credential, moment


def begin(conn, body, _role):
    identity, moment = permissions.authenticate(conn, body)
    if not permissions.visible_scope(conn, identity, moment):
        raise permissions.deny()
    key = code(body, "dialogue")
    conn.execute("INSERT INTO gallery_dialogues VALUES (?,?,?,?,0)", (key, identity["code"], identity["gallery"], moment))
    return {"dialogue": key, "gallery": identity["gallery"], "expires_at": identity["expires_at"], "turns": 0}


def latest(conn, dialogue):
    row = conn.execute(
        "SELECT * FROM dialogue_turns WHERE dialogue=? ORDER BY turn_no DESC LIMIT 1", (dialogue,),
    ).fetchone()
    return parse(row) if row else None


def parse(row):
    return {**dict(row), "focus": json.loads(row["focus"]), "selected": json.loads(row["selected"])}


def turn(conn, key, number):
    row = conn.execute(
        "SELECT * FROM dialogue_turns WHERE dialogue=? AND turn_no=?", (key, number),
    ).fetchone()
    if not row:
        raise permissions.deny()
    return parse(row)


def classify_focus(query):
    known = [part for part, expression in TOPICS.items() if search(expression, query.casefold())]
    return known if known else ["display_summary", "motif"]


def retained(previous, allowed):
    if not previous or not previous["selected"]:
        return []
    if not retrieval.restricted_replay(None, previous["selected"], allowed):
        return []
    return previous["selected"]


def match(conn, question, allowed, previous):
    focused = classify_focus(question)
    follow = bool(search(FOLLOWUPS, question.casefold()))
    if follow and previous and previous["selected"]:
        contextual = retained(previous, allowed)
        if not contextual:
            return "scope_changed", focused, []
        return "answered", focused, contextual
    hits = retrieval.rank(conn, allowed, question)
    matches = []
    for hit in hits[:2]:
        entry = {key: hit[key] for key in ("work", "work_revision", "grant_revision", "level")}
        matches.append(entry)
    return "answered" if matches else "no_supported_match", focused, matches


def ask(conn, body, _role):
    context, identity, moment = identify(conn, body)
    query = anonymous(body, "question", 2, 230)
    req = code(body, "request_ref")
    allowed = permissions.visible_scope(conn, identity, moment)
    previous = latest(conn, context["code"])
    if previous and previous["turn_no"] >= 100:
        raise BusinessError("Use a new reading conversation after one hundred requests", code="conversation_full")
    if conn.execute("SELECT 1 FROM dialogue_turns WHERE request_ref=?", (req,)).fetchone():
        raise BusinessError("Use a fresh request reference; replies are reevaluated against current authority", code="turn_replay")
    outcome, focus, selected = match(conn, query, allowed, previous)
    number = previous["turn_no"] + 1 if previous else 1
    conn.execute("INSERT INTO dialogue_turns VALUES (?,?,?,?,?,?,?,?)",
                 (context["code"], number, req, query, serial(focus), serial(selected), outcome, moment))
    return render(conn, turn(conn, context["code"], number), identity, moment)


def render(conn, row, identity, moment):
    allowed = permissions.visible_scope(conn, identity, moment)
    prefix = {"dialogue": row["dialogue"], "turn": row["turn_no"]}
    if not retrieval.restricted_replay(conn, row["selected"], allowed):
        return {**prefix, "status": "scope_changed", "answers": []}
    if row["outcome"] != "answered":
        return {**prefix, "status": row["outcome"], "answers": []}
    from domain.evidence import answer_sections

    items = answer_sections(conn, identity, moment, row["focus"], row["selected"])
    return {**prefix, "status": "answered" if items else "no_supported_match", "answers": items}


def history(conn, body, _role):
    ref, identity, moment = identify(conn, body)
    rows = conn.execute("SELECT * FROM dialogue_turns WHERE dialogue=? ORDER BY turn_no DESC LIMIT 20", (ref["code"],))
    return {"dialogue": ref["code"], "turns": [render(conn, parse(row), identity, moment) for row in rows]}


def close(conn, body, _role):
    context, _, _ = identify(conn, body)
    conn.execute("UPDATE gallery_dialogues SET closed=1 WHERE code=?", (context["code"],))
    return {"dialogue": context["code"], "closed": True}


def replay(conn, body, _role):
    ref, identity, moment = identify(conn, body)
    number = integer(body, "turn", 1, 100)
    return render(conn, turn(conn, ref["code"], number), identity, moment)


def context_state(conn, body, _role):
    current, identity, moment = identify(conn, body)
    last = latest(conn, current["code"])
    live = permissions.visible_scope(conn, identity, moment)
    if not last:
        return {"dialogue": current["code"], "status": "new", "can_follow_up": False, "turns": 0}
    report = render(conn, last, identity, moment)
    follow = bool(last["selected"]) and retrieval.restricted_replay(conn, last["selected"], live)
    return {"dialogue": current["code"], "status": report["status"], "can_follow_up": follow,
            "turns": last["turn_no"], "remaining_pass_seconds": identity["expires_at"] - moment}


def safe_timeline(conn, body, _role):
    current, identity, moment = identify(conn, body)
    allowed = permissions.visible_scope(conn, identity, moment)
    records = []
    query = "SELECT * FROM dialogue_turns WHERE dialogue=? ORDER BY turn_no"
    for row in conn.execute(query, (current["code"],)):
        parsed = parse(row)
        live = retrieval.restricted_replay(conn, parsed["selected"], allowed)
        outcome = parsed["outcome"] if live else "scope_changed"
        records.append({"turn": parsed["turn_no"], "outcome": outcome, "created_at": parsed["created_at"]})
    return {"dialogue": current["code"], "turns": records}
