"""The native purity lint follows the Python configuration and diagnostic contract."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.frontend.test_native_lint import run_lint
from tests.frontend.test_native_lint_names import ROOT

PROGRAM = """fn square(x: int32) -> int32:
    return x * x
fn shout(x: int32) -> int32:
    print(x)
    return x
pure fn cube(x: int32) -> int32:
    return square(x) * x
class Cell:
    pub n: int32 = 0
    pub fn read(self) -> int32:
        return self.n
    pub fn write(self) -> None:
        self.n += 1
fn main() -> None:
    let cell = Cell()
    cell.write()
    print(shout(cube(cell.read())))
"""


@pytest.mark.parametrize(("level", "status"), [("", 0), ("allow", 0), ("warn", 0), ("deny", 1)])
def test_native_pure_candidate_is_opt_in(
    native_codegen: Path, tmp_path: Path, level: str, status: int
) -> None:
    manifest = '[package]\nname = "pure_example"\nversion = "1.0.0"\n'
    if level:
        manifest += f'\n[lint]\n{level} = ["pure-candidate"]\n'
    (tmp_path / "sigil.toml").write_text(manifest)
    source = tmp_path / "main.sl"
    source.write_text(PROGRAM)

    result = run_lint(native_codegen, tmp_path, "--fix", "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (status, ""), result.stdout
    reported = json.loads(result.stdout)["diagnostics"]
    assert source.read_text() == PROGRAM
    if level in {"warn", "deny"}:
        assert [(item["rule"], item["line"]) for item in reported] == [("pure-candidate", 1), ("pure-candidate", 10)]
    else:
        assert reported == []

    environment = {**os.environ, "PYTHONPATH": str(ROOT)}
    environment.pop("SIGIL_NATIVE_FRONTEND", None)
    environment.pop("SIGIL_NATIVE_CODEGEN", None)
    expected = subprocess.run(
        [sys.executable, "-m", "src.cli", "lint", "--format=json", "main.sl"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert (expected.returncode, expected.stderr) == (status, ""), expected.stdout
    assert reported == json.loads(expected.stdout)["diagnostics"]
