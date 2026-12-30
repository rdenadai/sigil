"""The native verifier reports what the reference reports for the same program."""

import json
from pathlib import Path
from shutil import which
import subprocess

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


def findings(diagnostics: str) -> list[tuple[str, str, int, str]]:
    return [
        (item["code"], item["severity"], item["line"], item["message"])
        for item in json.loads(diagnostics)["diagnostics"]
    ]


@pytest.mark.skipif(which("z3") is None, reason="requires z3 on PATH")
@pytest.mark.parametrize("program", [CALLS, LOOPS, UNMODELLED, METHODS], ids=["calls", "loops", "unmodelled", "methods"])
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
