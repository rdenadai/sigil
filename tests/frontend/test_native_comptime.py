"""Check native compile-time scalar evaluation and error boundaries."""

import json
import os
from pathlib import Path
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_comptime_folds_calls_and_sizes_arrays(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """pure fn power(base: int64, exponent: int64) -> int64:
    return exponent == 0 ? 1 : base * power(base, exponent - 1)

const SIZE = comptime power(2, 3)

fn main() -> None:
    const exponent = 2
    let values: array[int32, SIZE] = ![1, 2, 3, 4, 5, 6, 7, 8]
    print(len(values))
    print(comptime power(10, exponent))
    print(comptime (3 > 2))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "8\n100\ntrue\n", "")


@pytest.mark.parametrize(
    ("source", "code", "message"),
    [
        ("fn main():\n    let n = 3\n    print(comptime (n + 1))\n", "E0405", "known at compile time"),
        ("const RESULT = comptime (2 // 0)\n", "E0380", "Division by zero"),
        (
            "fn divide(divisor: int32) -> int32:\n    return 2 // divisor\nconst RESULT = comptime divide(0)\n",
            "E0408",
            "division by zero",
        ),
        ("const RESULT = comptime (2147483647 + 1)\n", "E0408", "integer overflow"),
        (
            "fn count() -> int64:\n    print('effect')\n    return 1\nconst RESULT = comptime count()\n",
            "E0406",
            "effect",
        ),
        (
            "fn loop_forever() -> int64:\n    return loop_forever()\nconst RESULT = comptime loop_forever()\n",
            "E0409",
            "limit",
        ),
    ],
)
def test_native_comptime_rejects_unavailable_effectful_and_unbounded_values(
    native_codegen: Path, tmp_path: Path, source: str, code: str, message: str
) -> None:
    target = tmp_path / "main.sl"
    target.write_text(source, encoding="utf-8")
    checked = subprocess.run(
        [native_codegen, "check", "--format=json", target],
        cwd=tmp_path,
        env={**os.environ, "PATH": ""},
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert [(entry["code"], entry["stage"]) for entry in diagnostics] == [(code, "analyzer")]
    assert message in diagnostics[0]["message"]


@pytest.mark.e2e
def test_native_comptime_executes_local_assignments_and_ranges(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn tally(limit: int32) -> int32:
    let total = 0
    for value in 1..=limit:
        if value == 3:
            continue
        if value == 7:
            break
        total += value
    let remaining = 2
    loop remaining > 0:
        total += remaining
        remaining -= 1
    return total

fn descending() -> int32:
    let total = 0
    for value in 4..=2:
        total += value
    return total

const TOTAL = comptime tally(12)
const DOWN = comptime descending()

fn main() -> None:
    print(TOTAL)
    print(DOWN)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "21\n9\n", "")


@pytest.mark.e2e
def test_native_comptime_emits_rounded_float32_and_float64(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """fn fraction(numerator: float64, denominator: float64) -> float64:
    return numerator / denominator

const WIDE = comptime fraction(1.0, 3.0)
const NARROW = comptime (1.0 / 3.0)

fn main() -> None:
    print(WIDE)
    print(float64(NARROW))
    print(comptime int64(float64(-3.75)))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "0.3333333333333333\n0.3333333432674408\n-3\n",
        "",
    )
