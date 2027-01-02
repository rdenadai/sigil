"""#813: a field with no written type takes the type of any default, as in the reference."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, NATIVE_ONLY, compile_program, run_with_asan


# Coverage: docs/examples/03-advanced/15-records.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]

LIBRARY = """export const SIZE = 5

export fn label() -> string:
    return 'imported'

export record Point:
    x: int64 = 4
"""

OWNER = """from library import label

export record Tagged:
    tag = label()
"""

PROGRAM = """from library import SIZE, label, Point
from owner import Tagged

const WIDTH: int8 = 7
const NAMES = ['a', 'b']

record Settings:
    size = SIZE
    label = label()
    point = Point {}
    width = WIDTH
    names = NAMES
    later = count() + 1
    nested = Inner {}
    pair = (count(), name())
    table = {name(): count()}
    first = same(1)
    color = Color.Red

record Inner:
    text = name()

enum Color:
    Red
    Blue

enum Shape:
    Dot { text = name() }

record Box[T]:
    value: T
    count = count()

fn count() -> int64:
    return 2

fn name() -> string:
    return 'n'

fn same[T](value: T) -> T:
    return value

fn main():
    let it = Settings {}
    print(it.size, it.label, it.point.x, it.width, it.names)
    print(it.later, it.nested.text, it.pair, it.table, it.first, it.color)
    print(Tagged {}.tag, Box { value: 'v' }.count)
    match Shape.Dot {}:
        Dot { text } => print(text)
"""

EXPECTED = "5 imported 4 7 [a, b]\n3 n (2, n) {n: 2} 1 Red\nimported 2\nn\n"


def _write(tmp_path: Path, program: str) -> Path:
    (tmp_path / "library.sl").write_text(LIBRARY)
    (tmp_path / "owner.sl").write_text(OWNER)
    path = tmp_path / "inferred.sl"
    path.write_text(program)
    return path


def test_a_field_takes_the_type_of_its_default(tmp_path: Path) -> None:
    _write(tmp_path, PROGRAM)
    run_with_asan(tmp_path, PROGRAM, EXPECTED)


@NATIVE_ONLY
@pytest.mark.parametrize(
    ("source", "code", "message"),
    [
        ("record R:\n    item = LATER\n\nconst LATER = 1\n", "E0361", "Undefined variable 'LATER'"),
        ("record R:\n    item = R {}\n", "E0379", "Recursive record field involving 'R'"),
        ("fn one() -> int64:\n    return 1\n\nrecord R:\n    item = one\n", "E0381", "Record field cannot store"),
        ("record R:\n    item = []\n", "E0373", "Cannot infer the type of '[]'"),
        (
            "fn one() -> int64:\n    return 1\n\nrecord R:\n    item = one()\n\nfn take() -> string:\n"
            "    return R {}.item\n",
            "E0300",
            "int64",
        ),
    ],
)
def test_a_default_that_gives_no_usable_type_is_reported(tmp_path: Path, source: str, code: str, message: str) -> None:
    result = compile_program(_write(tmp_path, source + "\nfn main():\n    print(1)\n"), tmp_path / "build")
    assert result.returncode != 0
    assert code in result.stderr and message in result.stderr, result.stderr


TWO_RECORDS = """fn first() -> int64:
    return B {{}}.item

fn second() -> int64:
    return A {{}}.item

record A:
    item{kind} = first()

record B:
    item{kind} = second()
"""


@NATIVE_ONLY
@pytest.mark.parametrize("kind", ["", ": int64"], ids=["inferred", "written"])
@pytest.mark.parametrize(
    "source",
    [
        "fn make() -> int64:\n    return R {{}}.item\n\nrecord R:\n    item{kind} = make()\n",
        "fn outer() -> int64:\n    return inner()\n\nfn inner() -> int64:\n    let made = R {{}}\n    return 1\n\n"
        "record R:\n    item{kind} = outer()\n",
        TWO_RECORDS,
        "fn make() -> int64:\n    let made = E.A {{}}\n    return 1\n\nenum E:\n    A {{ item{kind} = make() }}\n",
    ],
    ids=["function", "two functions", "two records", "variant"],
)
def test_a_default_that_builds_itself_through_functions_is_rejected(tmp_path: Path, source: str, kind: str) -> None:
    result = compile_program(
        _write(tmp_path, source.format(kind=kind) + "\nfn main():\n    print(1)\n"), tmp_path / "build"
    )
    assert result.returncode != 0
    assert "E0379" in result.stderr and "needs itself" in result.stderr, result.stderr


def test_a_default_that_can_end_the_recursion_runs(tmp_path: Path) -> None:
    program = """fn make(left: int64) -> int64:
    if left > 0:
        return R {item: 2}.item
    return left > 0 ? R {}.item : 5

record R:
    item: int64 = make(0)

fn main():
    print(R {}.item, make(1))
"""
    run_with_asan(tmp_path, program, "5 2\n")
