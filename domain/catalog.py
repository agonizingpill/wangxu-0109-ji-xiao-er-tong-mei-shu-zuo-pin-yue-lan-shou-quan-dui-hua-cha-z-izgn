"""Store fabricated workshop artwork with sectioned descriptions and exact revisions."""
import json

from runtime.errors import BusinessError

from domain.inputs import anonymous, code, integer, privacy, serial

FIELDS = ("invented_title", "display_summary", "technique", "motif")


def gallery(conn, key):
    row = conn.execute("SELECT * FROM art_galleries WHERE code=?", (key,)).fetchone()
    if row is None:
        raise BusinessError("Exhibit collection not found", 404, code="gallery_missing")
    return dict(row)


def work(conn, key):
    row = conn.execute("SELECT * FROM catalog_works WHERE code=?", (key,)).fetchone()
    if row is None:
        raise BusinessError("Exhibit item not found", 404, code="work_missing")
    return dict(row)


def edition(conn, key, revision):
    row = conn.execute("SELECT * FROM work_editions WHERE work=? AND revision=?", (key, revision)).fetchone()
    if row is None:
        raise BusinessError("Exhibit edition not found", 404, code="edition_missing")
    result = dict(row)
    result["structure_labels"] = json.loads(result["structure_labels"])
    return result


def create_gallery(conn, body, _role):
    privacy(body)
    key = code(body, "gallery")
    label = anonymous(body, "synthetic_label", 4, 90)
    conn.execute("INSERT INTO art_galleries VALUES (?,?)", (key, label))
    return gallery(conn, key)


def catalog_revision(body):
    privacy(body)
    synopsis = {}
    for field, minimum, maximum in (
        ("invented_title", 2, 70),
        ("display_summary", 9, 200),
        ("technique", 5, 240),
        ("motif", 5, 240),
    ):
        synopsis[field] = anonymous(body, field, minimum, maximum)
    labels = body.get("structure_labels")
    if not isinstance(labels, list) or not 1 <= len(labels) <= 8:
        raise BusinessError("Add one to eight synthetic theme labels", 422, code="input")
    canonical = [anonymous({"label": item}, "label", 1, 35).casefold() for item in labels]
    if len(set(canonical)) != len(canonical):
        raise BusinessError("Synthetic gallery labels must be distinct", 422, code="label_duplicate")
    synopsis["structure_labels"] = canonical
    synopsis["source_ref"] = code(body, "source_ref")
    return synopsis


def write_edition(conn, work_key, revision, details):
    values = tuple(details[field] for field in FIELDS)
    conn.execute(
        "INSERT INTO work_editions VALUES (?,?,?,?,?,?,?,?)",
        (work_key, revision, *values, details["source_ref"], serial(details["structure_labels"])),
    )
    return {"work": work_key, "revision": revision, "parts": sorted(FIELDS)}


def register(conn, body, _role):
    key = code(body, "work")
    exhibit = code(body, "gallery")
    gallery(conn, exhibit)
    docket = code(body, "intake_ref")
    details = catalog_revision(body)
    conn.execute("INSERT INTO catalog_works VALUES (?,?,?,1)", (key, exhibit, docket))
    return write_edition(conn, key, 1, details)


def revise(conn, body, _role):
    key = code(body, "work")
    identity = work(conn, key)
    version = integer(body, "expected_revision", 1, 1_000_000)
    if identity["revision"] != version:
        raise BusinessError("A new exhibition description was already written", code="edition_stale")
    details = catalog_revision(body)
    original = edition(conn, key, version)
    if all(details[field] == original[field] for field in (*FIELDS, "structure_labels")):
        raise BusinessError("The edited work must contain revised display content", code="edition_same")
    updated = version + 1
    new = write_edition(conn, key, updated, details)
    conn.execute("UPDATE catalog_works SET revision=? WHERE code=?", (updated, key))
    return new


def own_metadata(conn, body, role):
    if role == "viewer":
        raise BusinessError("Visitor access requires a session pass", 403, code="forbidden")
    key = code(body, "work")
    item = work(conn, key)
    history = conn.execute(
        "SELECT revision,source_ref FROM work_editions WHERE work=? ORDER BY revision", (key,),
    )
    revisions = [{**dict(row), "current": row["revision"] == item["revision"]} for row in history]
    return {**item, "editions": revisions}


def work_state(conn, body, _role):
    exhibit = gallery(conn, code(body, "gallery"))
    row = conn.execute(
        "SELECT count(*) AS total,coalesce(sum(CASE WHEN revision>1 THEN 1 ELSE 0 END),0) AS revised "
        "FROM catalog_works WHERE gallery=?", (exhibit["code"],),
    ).fetchone()
    return {"gallery": exhibit["code"], "synthetic_label": exhibit["synthetic_label"], "work_count": row["total"],
            "revised_count": row["revised"]}


def current_excerpt(conn, work_key, revision, section):
    identity = work(conn, work_key)
    if identity["revision"] != revision:
        raise BusinessError("Artwork evidence refers to a superseded edition", code="edition_stale")
    if section not in FIELDS:
        raise BusinessError("Unknown exhibit evidence section", 422, code="input")
    text = edition(conn, work_key, revision)
    return {"section": section, "value": text[section], "source_ref": text["source_ref"]}


def inspect_catalogue(conn, body, _role):
    collection = gallery(conn, code(body, "gallery"))
    rows = conn.execute(
        "SELECT w.code,w.intake_ref,w.revision,e.source_ref,e.structure_labels FROM catalog_works w "
        "JOIN work_editions e ON (e.work,e.revision)=(w.code,w.revision) WHERE w.gallery=? ORDER BY w.code",
        (collection["code"],),
    )
    entries = []
    for item in rows:
        details = dict(item)
        labels = json.loads(details.pop("structure_labels"))
        entries.append({**details, "topic_count": len(labels)})
    return {"gallery": collection["code"], "provenance": entries}


def check_source(conn, body, _role):
    item = work(conn, code(body, "work"))
    given = code(body, "source_ref")
    view = edition(conn, item["code"], item["revision"])
    return {"work": item["code"], "current_edition": item["revision"],
            "source_matches": given == view["source_ref"]}
