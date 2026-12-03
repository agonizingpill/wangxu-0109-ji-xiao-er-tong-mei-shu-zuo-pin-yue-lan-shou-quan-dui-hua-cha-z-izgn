"""Shared lexical tokenization and ranking constants.

Kept separate from retrieval and indexing so the persistent index builder and
the live search path can share one tokenizer without importing each other.
"""
from collections import Counter
import re
from unicodedata import normalize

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


def vector(text):
    return Counter(tokens(text))
