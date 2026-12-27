"""Invoke the standalone check command with no tools on PATH."""

import os
import subprocess
from pathlib import Path


def run_check(binary: Path, cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [binary, "check", *args],
        cwd=cwd,
        env=os.environ | {"PATH": ""},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )
