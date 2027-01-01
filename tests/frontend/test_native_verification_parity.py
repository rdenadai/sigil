"""The native verifier reports what the reference reports for the same program."""

import json
import os
from pathlib import Path
from shutil import which
import subprocess
import sys

import pytest

from src import main as reference

CALLS = """pure fn clamp(value: int32) -> int32:
    ensures 0 <= result <= 10
    return value < 0 ? 0 : value > 10 ? 10 : value

pure fn double(value: int32) -> int32:
    return value * 2

pure fn use(value: int32) -> int32:
    ensures 0 <= result <= 20
    return double(clamp(value))

pure fn broken(value: int32) -> int32:
    ensures result < 5
    return clamp(value)
"""

LOOPS = """pure fn count(last: int8) -> int32:
    ensures result >= 0
    let total = 0
    for index in 0..10:
        invariant 0 <= total <= index
        total += 1
    return total

pure fn wrong() -> int32:
    let total = 0
    for index in 0..3:
        invariant total < 2
        total += 1
    return total
"""

UNMODELLED = """pure fn half(value: float64) -> float64:
    return value / 2.0

type Small = int32 where 0 <= value <= 100

pure fn same(value: Small) -> int32:
    return int32(value)
"""

METHODS = """class Counter:
    pub count: int32 = 0

    pub fn add(self, value: int32) -> int32:
        requires value > 0
        return value

    pub pure fn one(self) -> int32:
        return 1

pure fn last() -> int32:
    ensures result >= 0
    return 1
"""


VALUES = """record Span:
    first: int32
    last: int32
    invariant first <= last

enum Shape:
    Point
    Rect { width: int32 }

pure fn width(span: Span) -> int32:
    requires 0 <= span.first and span.last <= 100
    ensures result >= 0
    return span.last - span.first

pure fn area(shape: Shape) -> int32:
    ensures shape != Shape.Point or result == 0
    return match shape:
        Point => 0
        Rect { width } => width

pure fn pick(value: int32?) -> int32:
    ensures result > 0
    return value ?? 0
"""

LISTS = """pure fn first(items: list[int32]) -> int32:
    return items.get(0)

pure fn appended() -> int64:
    ensures result == 3
    let items = [1, 2]
    items.append(3)
    return items.len()

pure fn total(n: int32) -> int64:
    requires 0 <= n <= 1000
    ensures 0 <= result <= int64(n) * 1000
    decreases n
    return n == 0 ? 0 : int64(n) + total(n - 1)

pure fn two(n: int32) -> int64:
    requires n == 2
    ensures total(n) == 3
    return 0
"""


def findings(diagnostics: str) -> list[tuple[str, str, int, str]]:
    return [
        (item["code"], item["severity"], item["line"], item["message"])
        for item in json.loads(diagnostics)["diagnostics"]
    ]


@pytest.mark.skipif(which("z3") is None, reason="requires z3 on PATH")
@pytest.mark.parametrize("program", [CALLS, LOOPS, UNMODELLED, METHODS, VALUES, LISTS],
    ids=["calls", "loops", "unmodelled", "methods", "values", "lists"],)
def test_findings_match_the_reference(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], program: str
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(program, encoding="utf-8")
    assert reference.main(["--check", "--verify", "--format=json", str(source)]) == 0
    expected = findings(capsys.readouterr().out)
    checked = subprocess.run(
        [native_check_binary, "check", "--verify", "--format=json", source.name],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    assert findings(checked.stdout) == expected


FOLDED = """pure fn one(x: int32) -> int32:
    requires 1 < 2
    requires not (2 % 2 == 1) and 'a' != 'b'
    requires x > 0
    ensures 1.5 < 2.0
    ensures result > 0
    return x

pure fn use() -> int32:
    return one(1)

fn main():
    print(use())
"""


@pytest.mark.skipif(which("z3") is None, reason="requires z3 on PATH")
def test_removal_ignores_clauses_that_fold_to_true(standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path) -> None:
    compiler, environment = standalone_linker
    source = tmp_path / "main.sl"
    source.write_text(FOLDED, encoding="utf-8")
    root = Path(__file__).parents[2]
    # The reference must not hand its own stages to the native compiler.
    plain = {name: value for name, value in os.environ.items() if not name.startswith("SIGIL_")}
    plain["PYTHONPATH"] = str(root)
    summaries = []
    for command, variables in (([sys.executable, "-m", "src.cli"], plain), ([compiler], environment)):
        built = subprocess.run(
            [*command, "build", "--verify=remove", source.name],
            cwd=tmp_path,
            env=variables | {"PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            timeout=120,
            check=True,
        )
        summaries.append([line for line in (built.stdout + built.stderr).splitlines() if line.startswith("verified ")])
    assert summaries[0] == summaries[1] == ["verified 2 function(s), 0 not proven, 0 not verified; removed 2 check(s)"]
