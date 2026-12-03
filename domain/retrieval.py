"""Rank lexical segments only while their authorized edition scope is current."""
from collections import Counter
from math import log

from runtime.errors import BusinessError

from domain import catalog, indexing, permissions
from domain.inputs import anonymous, code
from domain.lexis import PRIVATE_FIELDS, PUBLIC_FIELDS, WEIGHTS, tokens


def allowed_fields(level):
    return PUBLIC_FIELDS + PRIVATE_FIELDS if level == "citations" else PUBLIC_FIELDS


def make_index(conn, allowed):
    entries = {}
    for key, consent in allowed.items():
        edition = catalog.edition(conn, key, consent["work_revision"])
        content = {field: edition[field] for field in allowed_fields(consent["level"])}
        if consent["level"] == "citations":
            content["labels"] = " ".join(edition["structure_labels"])
        vectors = {field: Counter(tokens(text)) for field, text in content.items()}
        entries[key] = {"consent": consent, "sections": content, "vectors": vectors}
    return entries


def permitted_vectors(entry):
    """Drop sections the pass cannot read; they never hit or score."""
    sections = allowed_fields(entry["consent"]["level"])
    return {field: vector for field, vector in entry["vectors"].items() if field in sections}


def score_model(model, query):
    query_terms = set(tokens(query))
    if not query_terms:
        return []
    frequencies = Counter()
    for entry in model.values():
        vectors = permitted_vectors(entry)
        possible = set().union(*(row.keys() for row in vectors.values()))
        frequencies.update(possible & query_terms)
    found = []
    for key, item in model.items():
        vectors = permitted_vectors(item)
        matched = {}
        total = 0.0
        for field, vector in vectors.items():
            hits = query_terms & vector.keys()
            if not any(len(token) >= 2 for token in hits):
                continue
            score = sum(log(1 + (len(model) - frequencies[t] + .5) / (frequencies[t] + .5))
                        * vector[t] / (vector[t] + .75) for t in sorted(hits))
            total += WEIGHTS[field] * score
            matched[field] = sorted(hits)
        if matched:
            found.append({"work": key, **item["consent"], "score": round(total, 5), "matched": matched})
    return sorted(found, key=lambda row: (-row["score"], row["work"]))[:6]


def rank(conn, allowed, query):
    # A whole request is answered from one index version. A building or
    # incomplete index never serves; the live path tokenizes the same content.
    model = indexing.load_active_model(conn, allowed)
    if model is None:
        model = make_index(conn, allowed)
    return score_model(model, query)


def explicit(conn, body, _role):
    identity, moment = permissions.authenticate(conn, body)
    allowed = permissions.visible_scope(conn, identity, moment)
    if not allowed:
        raise permissions.deny()
    query = anonymous(body, "query", 2, 220)
    candidates = []
    for hit in rank(conn, allowed, query):
        read = catalog.edition(conn, hit["work"], hit["work_revision"])
        candidates.append({"work": hit["work"], "edition": hit["work_revision"], "title": read["invented_title"],
                           "score": hit["score"], "match_sections": sorted(hit["matched"])})
    return {"gallery": identity["gallery"], "matches": candidates,
            "status": "found" if candidates else "no_supported_match"}


def exact_scope(conn, body, _role):
    identity, moment = permissions.authenticate(conn, body)
    allowed = permissions.visible_scope(conn, identity, moment)
    target = code(body, "work")
    if target not in allowed:
        raise permissions.deny()
    access = allowed[target]
    condition = catalog.edition(conn, target, access["work_revision"])
    return {"work": target, "title": condition["invented_title"], "revision": access["work_revision"],
            "available_sections": list(allowed_fields(access["level"]))}


def section(conn, identity, moment, work_key, section_name):
    allowed = permissions.visible_scope(conn, identity, moment)
    if work_key not in allowed or section_name not in allowed_fields(allowed[work_key]["level"]):
        raise permissions.deny()
    grant = allowed[work_key]
    item = catalog.current_excerpt(conn, work_key, grant["work_revision"], section_name)
    if grant["level"] != "citations":
        item.pop("source_ref")
    return {"work": work_key, **grant, **item}


def matching_sections(conn, body, _role):
    identity, moment = permissions.authenticate(conn, body)
    allowed = permissions.visible_scope(conn, identity, moment)
    if not allowed:
        raise permissions.deny()
    query = anonymous(body, "query", 2, 220)
    ranked = rank(conn, allowed, query)
    counts = Counter()
    for candidate in ranked:
        counts.update(list(candidate["matched"]))
    return {"scope": identity["gallery"], "match_count": len(ranked),
            "section_counts": [{"section": key, "matches": value} for key, value in sorted(counts.items())]}


def restricted_replay(conn, selected, allowed):
    for recorded in selected:
        now = allowed.get(recorded["work"])
        if now is None or any(recorded[key] != now[key] for key in ("work_revision", "grant_revision", "level")):
            return False
    return True


def browse(conn, body, _role):
    identity, moment = permissions.authenticate(conn, body)
    scope = permissions.visible_scope(conn, identity, moment)
    if not scope:
        raise permissions.deny()
    offset = body.get("offset", 0)
    limit = body.get("limit", 10)
    if type(offset) is not int or type(limit) is not int or not 0 <= offset <= 1000 or not 1 <= limit <= 30:
        raise BusinessError("Invalid current-gallery browse window", 422, code="input")
    ordered = sorted(scope)
    entries = []
    for key in ordered[offset:offset+limit]:
        witness = scope[key]
        authored = catalog.edition(conn, key, witness["work_revision"])
        entries.append({"work": key, "title": authored["invented_title"], "edition": witness["work_revision"],
                        "sections": list(allowed_fields(witness["level"]))})
    return {"gallery": identity["gallery"], "items": entries,
            "next_offset": offset + limit if len(ordered) > offset + limit else None}
