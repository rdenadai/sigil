"""The references of documents.sl, from `json`, `csv` and `tomllib` of Python."""

from __future__ import annotations

import csv
import io
import json
import tomllib
from functools import partial

JSON = [
    '{"id":1,"name":"Ana","tags":["new","gift"],"price":9.5,"active":true}',
    '{"id":2,"name":"Maçã \\"doce\\"\\n","tags":[],"price":0.25,"active":false}',
    '{"id":9007199254740993,"name":"\\u00e9\\ud83e\\udd8a","tags":["a","b","c","d"],"price":-3.5,"active":true}',
]
CSV = [
    'id,name,note\n1,Ana,ok\n2,"Souza, Bia","said ""hi"""\n3,,\n',
    'id,name,note\r\n4,Maçã,"two\nlines"\r\n5, spaced ,🦊\r\n',
]
# Written as `toml.dump` writes, so the text is also what the dump has to give.
TOML = [
    'title = "Shop"\nport = 8080\nratio = 0.5\n\n[owner]\nname = "Ana"\nactive = true\n',
    'name = "Maçã"\nsizes = [1, 2, 3]\n\n[[user]]\nid = 1\n\n[[user]]\nid = 2\n',
]
# Python has other words and other places for errors: these lines and columns are read off the texts of documents.sl.
MALFORMED = {
    "json": [(1, 9), (1, 6), (2, 8), (1, 10), (1, 7), (1, 1)],
    "csv": [(2, 1), (2, 1), (2, 6), (1, 1), (2, 4)],
    "toml": [(1, 5), (2, 1), (2, 2), (1, 13), (1, 5)],
}


def compact(value: object) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text, newline="")))


def written(text: str) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, list(rows(text)[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows(text))
    return out.getvalue()


def reference(operation: str) -> tuple[list[str], list[int]]:
    kind, _, action = operation.partition("_")
    if action == "malformed":
        places = MALFORMED[kind]
        return [f"{line}:{column}" for line, column in places], [line * 1000 + column for line, column in places]
    if operation in ("json_parse", "json_record"):
        found = [json.loads(text) for text in JSON]
        weights = [len(each) if action == "parse" else len(each["tags"]) + len(each["name"]) for each in found]
        return [compact(each) for each in found], weights
    if operation == "csv_parse":
        return [compact(rows(text)) for text in CSV], [len(rows(text)) for text in CSV]
    if operation == "toml_parse":
        tables = [tomllib.loads(text) for text in TOML]
        return [compact(table) for table in tables], [len(table) for table in tables]
    texts = {"json": [compact(json.loads(each)) for each in JSON], "csv": [written(each) for each in CSV], "toml": TOML}
    return [f"[{text}]" for text in texts[kind]], [len(text) for text in texts[kind]]


CASES = {
    name: ((name,), partial(reference, name), count)
    for name, count in {
        "json_parse": 100000,
        "json_record": 100000,
        "json_dump": 100000,
        "json_malformed": 100000,
        "csv_parse": 50000,
        "csv_dump": 50000,
        "csv_malformed": 100000,
        "toml_parse": 50000,
        "toml_dump": 50000,
        "toml_malformed": 100000,
    }.items()
}
