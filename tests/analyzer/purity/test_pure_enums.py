"""Enums in pure functions. See docs/examples/03-advanced/15g-enums.sl and docs/examples/04-expert/29-pure-functions.sl."""

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import errors

TYPES = """\
let seen: list[int32] = []
fn bump(x: int32) -> int32:
    seen.append(x)
    return x
enum Shape:
    Circle { r: int32 }
    Rect { w: int32, h: int32 = 2 }
    Bad { k: int32 = bump(1) }
    Bag { xs: list[int32] }
    Empty
enum Tree[T]:
    Leaf
    Node { value: T, rest: Tree[T] }
"""


@pytest.mark.parametrize(
    ("function", "expected"),
    [
        ("pure fn f(s: Shape) -> int32:\n    return match s:\n        Circle { r } => r\n        _ => 0\n", []),
        ("pure fn f(n: int32) -> Shape:\n    return n > 3 ? Shape.Circle { r: n } : Shape.Rect { w: n }\n", []),
        ("pure fn f(s: Shape) -> string:\n    return `{s} {s == Shape.Empty}`\n", []),
        ("pure fn f() -> Shape:\n    return Shape.Bad { k: 1 }\n", []),
        ("pure fn f(t: Tree[string]) -> Tree[string]:\n    return Tree.Node { value: 'a', rest: t }\n", []),
        ("pure fn f() -> Shape:\n    return Shape.Bad {}\n", ["E0390"]),
        (
            "pure fn f(s: Shape) -> int32:\n    match s:\n        Bag { xs } => xs.append(1)\n        _ => print(1)\n"
            "    return 1\n",
            ["E0391"],
        ),
        (
            "pure fn f(s: Shape) -> int32:\n    return match s:\n        Circle { r } => bump(r)\n        _ => 0\n",
            ["E0390"],
        ),
    ],
)
def test_a_pure_function_uses_an_enum(function: str, expected: list[str], tmp_path: Path) -> None:
    found = [code for code, _, _ in errors(tmp_path, TYPES + function + "fn main() -> None:\n    print(1)\n")]

    assert sorted(map(str, found)) == expected
