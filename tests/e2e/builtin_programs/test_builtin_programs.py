"""SEP-008: collection reductions, print, input, len, range, std collections and casts.

Each behaviour is a Sigil program next to what it must write, so the port of these tests to Sigil keeps the files:
`run/` has programs with their standard output (`.in` is their standard input), `trap/` programs that stop with a
runtime error, and `reject/` programs with the diagnostics of the analyzer, one `line code message` for each.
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
    run_program,
    run_with_asan,
)

# Coverage: docs/examples/01-basics/08b-collection-builtins.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP, NATIVE_ONLY]

HERE = Path(__file__).parent


def _programs(folder: str) -> list[object]:
    return [pytest.param(path, id=path.stem) for path in sorted((HERE / folder).glob("*.sl")) if path.stem[0] != "_"]


def _copy_modules(folder: str, tmp_path: Path) -> None:
    for module in (HERE / folder).glob("_*.sl"):
        (tmp_path / module.name).write_text(module.read_text())


@pytest.mark.parametrize("program", _programs("run"))
def test_program_output(tmp_path: Path, program: Path) -> None:
    _copy_modules("run", tmp_path)
    stdin = program.with_suffix(".in")
    input_data = stdin.read_text() if stdin.exists() else None
    run_with_asan(tmp_path, program.read_text(), program.with_suffix(".out").read_text(), input_data=input_data)


@pytest.mark.parametrize("program", _programs("trap"))
def test_runtime_error(tmp_path: Path, program: Path) -> None:
    result = run_program(tmp_path, program.read_text(), capture_native_output=True)

    assert result.returncode != 0, result.stdout
    assert program.with_suffix(".err").read_text() in result.stderr


@pytest.mark.parametrize("program", _programs("reject"))
def test_diagnostics(program: Path) -> None:
    command = [*compiler_command(), "check", "--format=json", str(program)]
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, check=False, timeout=HANG_SECONDS)
    entries = json.loads(result.stdout)["diagnostics"]

    reported = "".join(f"{entry['line']} {entry['code']} {entry['message']}\n" for entry in entries)
    assert reported == program.with_suffix(".txt").read_text()
