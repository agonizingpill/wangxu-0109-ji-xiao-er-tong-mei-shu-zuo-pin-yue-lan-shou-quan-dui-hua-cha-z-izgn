"""Apply guardian revision, edition coverage, explicit expiry, and opaque visitor passes."""
from hashlib import sha256
from secrets import token_urlsafe

from runtime.errors import BusinessError

from domain import catalog
from domain.inputs import choice, code, integer, now, privacy, visible

LEVELS = {"caption", "citations", "revoked"}
NO_ACCESS = "The requested gallery content is not currently accessible"


def deny():
    return BusinessError(NO_ACCESS, 403, code="view_access")


def last(conn, work):
    row = conn.execute(
        "SELECT * FROM guardian_permissions WHERE work=? ORDER BY grant_rev DESC LIMIT 1", (work,),
    ).fetchone()
    return dict(row) if row is not None else None


def write_grant(conn, body, _role):
    privacy(body)
    work_key = code(body, "work")
    item = catalog.work(conn, work_key)
    latest = last(conn, work_key)
    previous = latest["grant_rev"] if latest else 0
    if integer(body, "expected_revision", 0, 1_000_000) != previous:
        raise BusinessError("Another guardian authorization event arrived", code="grant_stale")
    if integer(body, "work_revision", 1, 1_000_000) != item["revision"]:
        raise BusinessError("Guardian authorization must bind current exhibit wording", code="edition_stale")
    level = choice(body, "level", LEVELS)
    proof = code(body, "authority_ref")
    opens = integer(body, "opens_at", 1, 4_102_444_800)
    expires = integer(body, "expires_at", 1, 4_102_444_800)
    if not 1 <= expires - opens <= 45 * 86400:
        raise BusinessError("Choose a bounded consent period for this exhibit", 422, code="input")
    if level == "revoked" and latest is None:
        raise BusinessError("No consent event is available to revoke", code="grant_missing")
    conn.execute("INSERT INTO guardian_permissions VALUES (?,?,?,?,?,?,?)",
                 (work_key, previous + 1, item["revision"], proof, level, opens, expires))
    return {"work": work_key, "grant_revision": previous + 1, "work_revision": item["revision"],
            "level": level, "expires_at": expires}


def active_grant(conn, work, moment):
    grant = last(conn, work["code"])
    if (not grant or grant["work_rev"] != work["revision"] or grant["level"] == "revoked"
        or not grant["opens_at"] <= moment < grant["expires_at"]):
        raise deny()
    return grant


def token_hash(secret):
    return sha256(secret.encode()).hexdigest()


def issue(conn, body, _role):
    key = code(body, "pass_code")
    gal = code(body, "gallery")
    catalog.gallery(conn, gal)
    desired = body.get("works")
    if not isinstance(desired, list) or not 1 <= len(desired) <= 30:
        raise BusinessError("Provide one to thirty exact artwork references", 422, code="input")
    keys = [code({"work": value}, "work") for value in desired]
    if len(set(keys)) != len(keys):
        raise BusinessError("A viewing pass cannot repeat an artwork", 422, code="scope_repeat")
    ttl = integer(body, "seconds", 1, 86400)
    moment = now(conn)
    grants = {}
    for work_key in keys:
        item = catalog.work(conn, work_key)
        if item["gallery"] != gal:
            raise deny()
        grants[work_key] = active_grant(conn, item, moment)
    expiry = min(moment + ttl, *(entry["expires_at"] for entry in grants.values()))
    secret = token_urlsafe(24)
    conn.execute("INSERT INTO visitor_passes VALUES (?,?,?,?,?,0)", (key, gal, token_hash(secret), moment, expiry))
    conn.executemany(
        "INSERT INTO pass_scopes VALUES (?,?,?,?)",
        [(key, work_key, entry["grant_rev"], entry["work_rev"]) for work_key, entry in grants.items()],
    )
    return {"access_pass": secret, "pass_code": key, "gallery": gal, "expires_at": expiry, "scoped_items": len(grants)}


def authenticate(conn, body):
    secret = visible(body, "access_pass", 20, 100)
    stored = conn.execute(
        "SELECT * FROM visitor_passes WHERE secret_hash=?", (token_hash(secret),),
    ).fetchone()
    moment = now(conn)
    if stored is None or stored["disabled"] or not stored["created_at"] <= moment < stored["expires_at"]:
        raise deny()
    return dict(stored), moment


def visible_scope(conn, identity, moment):
    rows = conn.execute("SELECT * FROM pass_scopes WHERE pass_code=? ORDER BY work", (identity["code"],))
    output = {}
    for edge in rows:
        item = catalog.work(conn, edge["work"])
        try:
            grant = active_grant(conn, item, moment)
        except BusinessError as error:
            if error.code != "view_access":
                raise
            continue
        if (edge["work_rev"], edge["grant_rev"]) != (item["revision"], grant["grant_rev"]):
            continue
        output[item["code"]] = {"work_revision": item["revision"], "grant_revision": grant["grant_rev"], "level": grant["level"]}
    return output


def revoke_pass(conn, body, _role):
    key = code(body, "pass_code")
    changed = conn.execute("UPDATE visitor_passes SET disabled=1 WHERE code=? AND disabled=0", (key,)).rowcount
    if not changed:
        raise BusinessError("Viewing pass is already unavailable", 404, code="pass_missing")
    return {"pass_code": key, "disabled": True}


def status(conn, body, _role):
    identity, moment = authenticate(conn, body)
    allowed = visible_scope(conn, identity, moment)
    return {"gallery": identity["gallery"], "expires_at": identity["expires_at"],
            "viewable_count": len(allowed), "active": bool(allowed)}


def consent_history(conn, body, _role):
    case = catalog.work(conn, code(body, "work"))
    moment = now(conn)
    related = conn.execute(
        "SELECT grant_rev,work_rev,level,authority_ref,opens_at,expires_at FROM guardian_permissions "
        "WHERE work=? ORDER BY grant_rev", (case["code"],),
    )
    rows = [dict(item) for item in related]
    for item in rows:
        item["current"] = item is rows[-1]
        item["active_now"] = item["current"] and item["work_rev"] == case["revision"] and (
            item["level"] != "revoked" and item["opens_at"] <= moment < item["expires_at"]
        )
    return {"work": case["code"], "authorization_history": rows}


def disclosure_counts(conn, body, _role):
    token, moment = authenticate(conn, body)
    totals = {"caption": 0, "citations": 0}
    for scope in visible_scope(conn, token, moment).values():
        totals[scope["level"]] += 1
    return {"gallery": token["gallery"], "coverage": totals, "active": sum(totals.values()) > 0}
