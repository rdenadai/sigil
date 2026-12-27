"""Compare the native name lints with the Python implementation on the same programs."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.frontend.test_native_lint import run_lint

ROOT = Path(__file__).resolve().parents[2]

UTIL = """export fn double(value: int32) -> int32:
    return value * 2

export fn triple(value: int32) -> int32:
    return value * 3

export record Point:
    x: int32
    y: int32

export protocol Named:
    named: int32

export protocol Aged:
    aged: int32

export protocol Shown:
    shown: int32
"""

CASES = [
    (
        """fn f(value: int32) -> int32:
    let total = value
    if value > 1:
        let total = 2
        print(total)
    for i in 0..2:
        let value = i
        print(value)
    let written = 0
    written := 5
    let unused = 1
    return total
fn main() -> None:
    print(f(1))
""",
        {"unused-variable", "shadowed-variable"},
    ),
    (
        """from util import double, triple as unused_one
import util
import util as u
fn main() -> None:
    print(double(1))
    print(u.triple(2))
""",
        {"unused-import"},
    ),
    (
        """from util import triple
import util
fn main() -> None:
    print(util.triple(2))
""",
        {"unused-import"},
    ),
    (
        """fn show(early: Early) -> None:
    print(early is Part)

type Early = Union[Part, string]
type Part = int32
type Unused = Part
export type Public = int32
type _Quiet = int32

fn main() -> None:
    show(1)
""",
        {"unused-alias"},
    ),
    (
        """export let shared: int32 = 1
export let (width, height) = (10, 20)
const hidden: int32 = 2
const reexported: int32 = 3
export reexported

fn show(argument: int32) -> None:
    print(1)
fn main() -> None:
    show(5)
""",
        {"unused-variable"},
    ),
    (
        """fn main() -> None:
    let (first, _second) = (1, 2)
    for index in 0..2:
        print(1)
    match (1, 2):
        (1, n) => print(1)
        (_, m) => print(m)
""",
        {"unused-variable"},
    ),
    (
        """enum Shape:
    Circle { radius: int32 }
    Empty
fn first(shape: Shape) -> int32:
    return match shape:
        Circle => 1
        Empty => 2
fn second(shape: Shape) -> int32:
    return match shape:
        Circle { radius } => 1
        Emty => 2
""",
        {"unused-variable"},
    ),
    (
        """from util import double, triple, Point
fn first(points: list[Point]) -> int64:
    return len(points)
fn main() -> None:
    let base = 2
    let f = lambda n: int32 -> int32 => n + base
    let p = Point { x: 1, y: 2 }
    print(Point { ...p, x: 3 }.x)
    print(f(base |> double))
    print(first([]))
""",
        {"unused-import"},
    ),
    (
        """from util import Named, Aged, Shown, triple

export protocol Person(Named):
    pass

export fn show[T: Aged & Shown](value: T) -> int32:
    return value.aged
""",
        {"unused-import"},
    ),
]


@pytest.mark.parametrize(("program", "rules"), CASES)
def test_native_name_findings_match_python(
    native_codegen: Path, tmp_path: Path, program: str, rules: set[str]
) -> None:
    (tmp_path / "util.sl").write_text(UTIL)
    (tmp_path / "main.sl").write_text(program)
    environment = {**os.environ, "PYTHONPATH": str(ROOT)}
    for key in ("SIGIL_NATIVE_FRONTEND", "SIGIL_NATIVE_CODEGEN"):
        environment.pop(key, None)
    expected = subprocess.run(
        [sys.executable, "-m", "src.cli", "lint", "--format=json", "main.sl"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=20,
    )
    result = run_lint(native_codegen, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (expected.returncode, expected.stderr) == (0, ""), result.stdout
    reference = json.loads(expected.stdout)["diagnostics"]
    assert {finding["rule"] for finding in reference} == rules
    assert json.loads(result.stdout)["diagnostics"] == reference
