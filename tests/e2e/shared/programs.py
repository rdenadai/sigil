"""Shared Sigil helpers for the native `std.system.shared` tests. Coverage program:
docs/examples/04-expert/21e-shared-memory.sl."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest

PRELUDE = (
    "import std.system.shared as shared\nfrom std.system.shared import SharedBuffer, SharedError\n\n"
    # One word for the outcome of an operation.
    "fn word[T](result: Result[T, SharedError]) -> string:\n"
    "    return match result:\n        Err(e) => `{e.reason}`\n        _ => 'ok'\n\n"
)
# Where Linux shows named shared memory as files.
SHM = Path("/dev/shm")


def program(*lines: str, prelude: str = "", is_async: bool = False) -> str:
    """A main with the lines, after the shared helpers."""
    body = "".join(f"    {line}\n" for line in lines)
    start = "async fn main()" if is_async else "fn main()"
    return f"{PRELUDE}{prelude}{start} -> Result[None, SharedError]:\n{body}    return Ok(None)\n"


@pytest.fixture
def name() -> Iterator[str]:
    """A name that no other test uses, removed at the end."""
    chosen = f"sigil-test.{uuid.uuid4().hex[:16]}"
    yield chosen
    (SHM / chosen).unlink(missing_ok=True)
