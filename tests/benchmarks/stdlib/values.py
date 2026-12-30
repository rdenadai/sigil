"""The references of values.sl, from `re`, `urllib.parse` and `datetime` of Python."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from functools import partial
from urllib.parse import parse_qs, quote, urljoin, urlsplit

DATE = r"(\d{4})-(\d\d)-(\d\d)"
PATTERNS = [DATE, r"\s*[,;]\s*", r"[a-z_]+@[a-z]+\.[a-z]{2,}", r"(?:ab|cd)*e+?f"]
TEXTS = [
    "due 2026-12-25, paid 2026-12-30; late",
    "maçã , pêra;uva,  figo ; 1999-01-02",
    "nothing to find in this line at all",
]
PARTS = ["a/b é", "Ana & Bia=ok?", "plain-text_1.0~", "100% 🦊 #frag+"]
URLS = [
    "https://example.com/search?tag=sigil&tag=new&q=a%20b#top",
    "http://ana@host.test:8080/a/b%2Fc/d",
    "https://example.com/",
]
DATES = ["2026-01-31T23:59:59Z", "2024-02-28T12:00:00Z", "1999-12-31T00:00:01Z", "2000-03-01T06:30:00Z"]
REJECTED = {"regex_malformed": 5, "url_malformed": 5, "date_malformed": 5}


def bracketed(texts: list[str]) -> tuple[list[str], list[int]]:
    return [f"[{text}]" for text in texts], [len(text) for text in texts]


def regex(operation: str) -> tuple[list[str], list[int]]:
    if operation == "regex_compile":
        found = [bool(re.search(pattern, "ab@cd.ef 2026-12-25, ef", re.ASCII)) for pattern in PATTERNS]
        return [str(each).lower() for each in found], [1] * len(PATTERNS)
    if operation == "regex_replace":
        return bracketed([re.sub(DATE, r"\3/\2/\1", text) for text in TEXTS])
    if operation == "regex_split":
        pieces = [re.split(PATTERNS[1], text) for text in TEXTS]
        return ["/".join(each) for each in pieces], [len(each) for each in pieces]
    matches = [list(re.finditer(DATE, text)) for text in TEXTS]
    shown = [f"{m.start()} {m.end()} {m[0]} {m[2]}" for each in matches for m in each]
    return shown, [len(each) for each in matches]


def url(operation: str) -> tuple[list[str], list[int]]:
    if operation == "url_codec":
        encoded = [quote(part, safe="") for part in PARTS]
        shown = [f"{code} {part}" for code, part in zip(encoded, PARTS, strict=True)]
        return shown, [len(code) + len(part) for code, part in zip(encoded, PARTS, strict=True)]
    if operation == "url_write":
        return bracketed(URLS)  # Each URL is already in the form that Sigil writes.
    if operation == "url_join":
        return bracketed([urljoin(each, "../help?page=2") for each in URLS])
    shown, weights = [], []
    for split in map(urlsplit, URLS):
        port = split.port or {"http": 80, "https": 443}[split.scheme]
        shown.append(
            f"{split.scheme} {split.username or ''} {split.hostname} {port} {split.path} {split.fragment}",
        )
        shown += [f"{name}={','.join(parse_qs(split.query).get(name, []))}" for name in ("tag", "q")]
        weights.append(len(split.path))
    return shown, weights


def date(operation: str) -> tuple[list[str], list[int]]:
    dates = [datetime.fromisoformat(text).astimezone(UTC) for text in DATES]
    if operation == "date_parse":
        shown = [f"{d.year} {d.month} {d.day} {d.hour} {d.minute} {d.second}" for d in dates]
        return shown, [d.day + d.second for d in dates]
    if operation == "date_format":
        return bracketed([d.strftime("%d/%m/%Y %H:%M:%S") for d in dates])
    later = [d + timedelta(days=45) for d in dates]
    return [f"{d:%Y-%m-%d} {d.isoweekday()} {45 * 24}" for d in later], [d.day for d in later]


def reference(operation: str) -> tuple[list[str], list[int]]:
    if operation in REJECTED:
        return ["[rejected]"] * REJECTED[operation], [len("rejected")] * REJECTED[operation]
    return {"regex": regex, "url": url, "date": date}[operation.partition("_")[0]](operation)


CASES = {
    name: ((name,), partial(reference, name), count)
    for name, count in {
        "regex_compile": 20000,
        "regex_find": 100000,
        "regex_replace": 100000,
        "regex_split": 100000,
        "regex_malformed": 100000,
        "url_parse": 100000,
        "url_write": 100000,
        "url_join": 100000,
        "url_codec": 100000,
        "url_malformed": 100000,
        "date_parse": 100000,
        "date_format": 100000,
        "date_math": 100000,
        "date_malformed": 100000,
    }.items()
}
