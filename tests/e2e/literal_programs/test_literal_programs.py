"""Literals: SEP-020 numeric suffixes and SEP-005 text escapes.

Each behaviour is a Sigil program next to what it must write, so the port of these tests to Sigil keeps the files:
`run/` has programs with their standard output, and `reject/` programs with the diagnostics of the analyzer, one
`line code message` for each. A `_*.sl` file is a module that a program of `run/` imports.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests.e2e.native_harness import (
    E2E_SKIP,
    HANG_SECONDS,
    NATIVE_ONLY,
    ROOT,
    compiler_command,
    run_with_asan,
)

# Coverage: docs/examples/03-advanced/19-custom-numeric-literals.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP, NATIVE_ONLY]

HERE = Path(__file__).parent


def _programs(folder: str) -> list[object]:
    return [pytest.param(path, id=path.stem) for path in sorted((HERE / folder).glob("*.sl")) if path.stem[0] != "_"]


@pytest.mark.parametrize("program", _programs("run"))
def test_program_output(tmp_path: Path, program: Path) -> None:
    for module in program.parent.glob("_*.sl"):
        (tmp_path / module.name).write_text(module.read_text())
    run_with_asan(tmp_path, program.read_text(), program.with_suffix(".out").read_text())


@pytest.mark.parametrize("program", _programs("reject"))
def test_diagnostics(program: Path) -> None:
    command = [*compiler_command(), "check", "--format=json", str(program)]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=HANG_SECONDS)
    entries = json.loads(result.stdout)["diagnostics"]

    reported = "".join(f"{entry['line']} {entry['code']} {entry['message']}\n" for entry in entries)
    assert reported == program.with_suffix(".txt").read_text()
