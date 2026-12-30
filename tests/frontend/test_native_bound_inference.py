"""All protocol bounds on a parameter participate in call inference."""

import json
from pathlib import Path
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run

PROGRAM = """protocol Source[T]:
    fn pull(self) -> T
protocol Sink[T]:
    fn push(self, value: T) -> None
class Box:
    pub fn pull(self) -> string:
        return 'read'
    pub fn push(self, value: {accepted}) -> None:
        print(value)
fn copy[E, T: {bounds}](item: T) -> E:
    let value = item.pull()
    item.push(value)
    return value
fn main() -> None:
    let result = copy({argument})
    print(result)
"""


@pytest.mark.e2e
@pytest.mark.parametrize("bounds", ["Source[E] & Sink[E]", "Sink[E] & Source[E]"])
@pytest.mark.parametrize("case", ["consistent", "conflict", "missing"])
def test_infer_through_all_protocol_bounds(native_codegen: Path, tmp_path: Path, bounds: str, case: str) -> None:
    # The bootstrap analyzer accepts explicit type arguments, but
    # skips deductions from a conjunction when no annotation supplies E.
    source = tmp_path / "main.sl"
    source.write_text(
        PROGRAM.format(
            bounds=bounds,
            argument="1" if case == "missing" else "Box()",
            accepted="int32" if case == "conflict" else "string",
        ),
        encoding="utf-8",
    )
    result = subprocess.run(
        [native_codegen, "check", "--format=json", source], text=True, capture_output=True, check=True
    )
    diagnostics = json.loads(result.stdout)["diagnostics"]
    if case == "consistent":
        assert diagnostics == []
        run = build_and_run(native_codegen, tmp_path)
        assert (run.returncode, run.stdout, run.stderr) == (0, "read\nread\n", "")
        return
    [error] = diagnostics
    assert (error["line"], error["column"]) == (15, 18)
    if case == "missing":
        assert error["code"] == "E0373"
        assert error["note"] == f"'E' comes from the bound `{bounds}` of 'T', and int32 does not satisfy it"
    else:
        assert error["code"] == "E0304"
        operation = "push" if bounds.startswith("Source") else "pull"
        assert f"method '{operation}' has incompatible signature" in error["message"]
