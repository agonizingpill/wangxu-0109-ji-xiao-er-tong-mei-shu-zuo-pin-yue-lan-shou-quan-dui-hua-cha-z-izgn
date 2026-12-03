"""Constrain synthetic gallery vocabulary, opaque references and request times."""
from hashlib import sha256
import json
import re
import unicodedata

from runtime.errors import BusinessError

PII_KEYS = {"name", "child_name", "guardian_name", "phone", "address", "email", "health_data", "patient"}
PERSONAL_PATTERN = re.compile(r"[A-Z0-9._+%-]+@[A-Z0-9.-]+\.[A-Z]{2,}|(?<!\d)(?:\+\d[ -]?)?(?:\d[ -]?){10,13}(?!\d)", re.I)


def visible(body, field, low=1, high=250):
    item = body.get(field)
    if not isinstance(item, str):
        raise BusinessError(f"{field} must contain visible text", 422, code="input")
    item = unicodedata.normalize("NFKC", item).strip()
    if not low <= len(item) <= high or any(ord(ch) < 32 for ch in item):
        raise BusinessError(f"{field} has unsupported characters or length", 422, code="input")
    return item


def anonymous(body, field, low=1, high=250):
    item = visible(body, field, low, high)
    if PERSONAL_PATTERN.search(item):
        raise BusinessError("Synthetic exhibit fields must not contain personal contact details", 422, code="private_fields")
    return item


def privacy(body):
    if PII_KEYS & set(body):
        raise BusinessError("Personal identifiers are outside the synthetic exhibit catalog", 422, code="private_fields")


def code(body, field):
    result = visible(body, field, 3, 35)
    if not re.fullmatch(r"[A-Z0-9-]+", result):
        raise BusinessError(f"{field} must be an opaque exhibit reference", 422, code="input")
    return result


def integer(body, field, low, high):
    value = body.get(field)
    if type(value) is not int or not low <= value <= high:
        raise BusinessError(f"{field} requires a supported integer", 422, code="input")
    return value


def choice(body, field, choices):
    result = visible(body, field, 1, 40)
    if result not in choices:
        raise BusinessError(f"{field} is outside the supported choices", 422, code="input")
    return result


def now(conn):
    return conn.execute("SELECT CAST(strftime('%s','now') AS integer)").fetchone()[0]


def serial(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return sha256(serial(value).encode()).hexdigest()
