"""Rank lexical segments only while their authorized edition scope is current."""
from collections import Counter
from math import log
import re
from unicodedata import normalize

from runtime.errors import BusinessError

from domain import catalog, permissions
from domain.inputs import anonymous, code

TOKENS = re.compile(r"[a-z0-9]+|[\u3040-\u30ff\u3400-\u9fff]+", re.I)
HAN = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]+")
PUBLIC_FIELDS = ("invented_title", "display_summary")
PRIVATE_FIELDS = ("technique", "motif")
WEIGHTS = {"invented_title": 3, "display_summary": 2, "technique": 1.5, "motif": 1.5, "labels": 1.1}
STOP = {"and", "what", "how", "it", "this", "that", "was", "the", "many", "do", "of"}


def tokens(value):
    raw = TOKENS.findall(normalize("NFKC", value).casefold())
    result = []
    for item in raw:
        if HAN.fullmatch(item):
            result.extend(item)
            result.extend(item[i:i+2] for i in range(len(item) - 1))
        elif item not in STOP:
            result.append(item)
    return result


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


def rank(conn, allowed, query):
    model = make_index(conn, allowed)
    query_terms = set(tokens(query))
    if not query_terms:
        return []
    frequencies = Counter()
    for entry in model.values():
        possible = set().union(*(row.keys() for row in entry["vectors"].values()))
        frequencies.update(possible & query_terms)
    found = []
    for key, item in model.items():
        matched = {}
        total = 0.0
        for field, vector in item["vectors"].items():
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
