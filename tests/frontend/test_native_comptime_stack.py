"""Check source call chains on standalone comptime diagnostics."""

import json
import re
from pathlib import Path

from tests.frontend.native_check import run_check


def test_native_comptime_failure_shows_imported_and_recursive_source_calls(
    native_check_binary: Path, tmp_path: Path
) -> None:
    (tmp_path / "remote.sl").write_text(
        """fn inner(divisor: int64) -> int64:
    return 12 // divisor

export fn exported(divisor: int64) -> int64:
    return inner(divisor)
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        """from remote import exported as imported

fn recurse(level: int64) -> int64:
    if level == 0:
        return 12 // level
    return 1 + recurse(level - 1)

fn start(level: int64) -> int64:
    return recurse(level)

fn divide[T](value: T, divisor: int64) -> int64:
    return 12 // divisor

fn specialized(divisor: int64) -> int64:
    return divide[int64](4, divisor)

class Divider:
    hint: int64

    fn new(hint: int64):
        self.hint = hint

    pub fn divide(self, divisor: int64) -> int64:
        return 12 // divisor

    pub static fn static_divide(divisor: int64) -> int64:
        return 12 // divisor

fn instance(divisor: int64) -> int64:
    let obj = Divider(1)
    return obj.divide(divisor)

fn from_class(divisor: int64) -> int64:
    return Divider.static_divide(divisor)

const A = comptime(imported(0))
const B = comptime(start(3))
const C = comptime(specialized(0))
const D = comptime(divide[int64](4, 0))
const E = comptime(instance(0))
const F = comptime(from_class(0))

fn main():
    print(A)
""",
        encoding="utf-8",
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, "")
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [(item["line"], item["code"], item["note"]) for item in diagnostics] == [
        (36, "E0408", "in 'inner', called by 'exported'"),
        (37, "E0408", "in 'recurse' (4 calls), called by 'start'"),
        (38, "E0408", "in 'specialized'"),
        (39, "E0408", None),
        (40, "E0408", "in 'instance'"),
        (41, "E0408", "in 'from_class'"),
    ]
    assert all(item["message"] == "the evaluation failed: division by zero" for item in diagnostics)


def test_native_comptime_failure_keeps_the_innermost_calls_and_the_outermost_caller(
    native_check_binary: Path, tmp_path: Path
) -> None:
    functions = ["fn f0(divisor: int64) -> int64:\n    return 12 // divisor\n"]
    functions.extend(
        f"fn f{index}(divisor: int64) -> int64:\n    return f{index - 1}(divisor)\n" for index in range(1, 11)
    )
    functions.append("const VALUE = comptime(f10(0))\n\nfn main():\n    print(VALUE)\n")
    (tmp_path / "main.sl").write_text("\n".join(functions), encoding="utf-8")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, "")
    [diagnostic] = json.loads(result.stdout)["diagnostics"]
    assert diagnostic["code"] == "E0408"
    assert diagnostic["note"] == (
        "in 'f0', called by 'f1', called by 'f2', called by 'f3', called by 'f4', "
        "called by 'f5', called by 'f6', called by ..., called by 'f10'"
    )


def test_native_comptime_depth_limit_reports_an_open_call_chain(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn forever(level: int64) -> int64:
    return 1 + forever(level + 1)

fn start(level: int64) -> int64:
    return forever(level)

const VALUE = comptime(start(1))

fn main():
    print(VALUE)
""",
        encoding="utf-8",
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, "")
    [diagnostic] = json.loads(result.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["column"]) == ("E0409", 7, 15)
    assert re.fullmatch(r"in 'forever' \([1-9][0-9]+ calls\), called by 'start'", diagnostic["note"])


def test_native_comptime_step_limit_reports_open_source_calls(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn repeat(seed: int64) -> int64:
    let value = seed
    loop:
        value += 1
    return value

fn start(seed: int64) -> int64:
    return repeat(seed)

const VALUE = comptime(start(1))

fn main():
    print(VALUE)
""",
        encoding="utf-8",
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, "")
    [diagnostic] = json.loads(result.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["column"]) == ("E0409", 10, 15)
    assert diagnostic["note"] == "in 'repeat', called by 'start'"


def test_native_comptime_checks_preconditions_before_matrix_operations(native_check_binary: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.numbers.stats as stats

fn middle(values: list[float64]) -> float64:
    return stats.median(values)

const EVEN = comptime(middle([3.0, 1.0, 2.0, 4.0]))
const ODD = comptime(middle([4.0, 1.0, 3.0]))
const EMPTY = comptime(middle([]))

fn main():
    print(EVEN)
    print(ODD)
""",
        encoding="utf-8",
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, "")
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [(item["line"], item["code"], item["note"]) for item in diagnostics] == [
        (8, "E0408", "in 'median', called by 'middle'"),
    ]
    assert "precondition failed" in diagnostics[0]["message"]
