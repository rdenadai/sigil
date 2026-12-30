"""The references of response.sl (#710), from `json` of Python."""

from __future__ import annotations

import json
from functools import partial

RECORDS = {"small": 1, "large": 100}


def reference(operation: str, payload: str) -> tuple[list[str], list[int]]:
    count = RECORDS[payload]
    users = [{"id": i, "name": f'Ana "{i}" é\n', "admin": i % 2 == 0} for i in range(count)]
    text = json.dumps(users, separators=(",", ":"), ensure_ascii=False)
    size = len(text.encode())
    if operation in ("to_json", "dump", "encode", "write"):
        return [text], [{"to_json": count, "dump": len(text), "encode": size, "write": size}[operation]]
    headers = ["application/problem+json", "7"] if operation == "respond_headers" else ["application/json", "-"]
    return [*headers, text], [200 + size]


CASES = {
    f"response_{operation}_{payload}": ((operation, payload), partial(reference, operation, payload), count)
    for payload, count in (("small", 100000), ("large", 2000))
    for operation in ("to_json", "dump", "encode", "write", "respond", "respond_ready", "respond_headers", "assemble")
}
