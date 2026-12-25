"""Shared Sigil helpers for the native `std.system.process` tests. Coverage program:
docs/examples/04-expert/21d-child-processes.sl."""

from __future__ import annotations

import time
from pathlib import Path

PRELUDE = (
    "import std.formats.encoding as encoding\nimport std.files.io as io\nimport std.system.process as process\nimport std.chrono.time as time\n"
    "from std.system.process import Child, ExitStatus, Pipe, ProcessError, ProcessResult, Stdio\n\n"
    # One word for the outcome of an operation.
    "fn word[T](result: Result[T, ProcessError]) -> string:\n"
    "    return match result:\n        Err(e) => `{e.reason}`\n        _ => 'ok'\n\n"
    "fn shown(status: ExitStatus) -> string:\n"
    "    if status.code is None:\n        return `signal {status.signal ?? -1}`\n"
    "    return `exit {status.code ?? -1}`\n\n"
    "fn text(data: list[byte]) -> string:\n    return encoding.from_utf8_lossy(data)\n\n"
)
MAIN = "async fn main() -> Result[None, ProcessError]:\n"


def program(*lines: str, prelude: str = "") -> str:
    """An async main with the lines, after the shared helpers."""
    body = "".join(f"    {line}\n" for line in lines)
    return f"{PRELUDE}{prelude}{MAIN}{body}    return Ok(None)\n"


def running_with(marker: str) -> list[int]:
    """The pids of processes whose command line holds the marker."""
    found = []
    for entry in Path("/proc").iterdir():
        try:
            if entry.name.isdigit() and marker.encode() in (entry / "cmdline").read_bytes():
                found.append(int(entry.name))
        except OSError:
            continue
    return found


def gone(marker: str) -> bool:
    """Whether every process with the marker has ended; a killed child may take a moment to vanish."""
    deadline = time.monotonic() + 5
    while running_with(marker):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True
