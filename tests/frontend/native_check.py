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


def build_errors(binary: Path, cwd: Path) -> list[dict[str, object]]:
    """Read mandatory evaluation diagnostics, including their call stacks."""
    result = subprocess.run(
        [binary, "build", "main.sl"],
        cwd=cwd,
        env=os.environ | {"PATH": ""},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 1, result.stderr
    assert not (cwd / "build" / "main").exists()
    diagnostics = []
    for block in result.stderr.split("error[")[1:]:
        title, location, *lines = block.splitlines()
        code, message = title.split("]: ", 1)
        _, line, column = location.rsplit(":", 2)
        note = next((item.split("= note: ", 1)[1] for item in lines if "= note: " in item), None)
        diagnostics.append({"code": code, "message": message, "line": int(line), "column": int(column), "note": note})
    assert diagnostics, result.stderr
    return diagnostics
