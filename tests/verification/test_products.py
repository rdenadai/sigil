"""Records and tuples in proofs.

Coverage program: docs/examples/04-expert/32-static-verification.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.verification import verify
from tests.verification.programs import analyze
from tests.verification.solver import needs_z3

pytestmark = needs_z3

TYPES = """type Small = int32 where 0 <= value <= 100

record Point:
    x: int32
    y: Small = 0

record Span:
    first: int32
    last: int32
    invariant first <= last

record Line:
    name: float64
    span: Span

record Box[T]:
    value: T

record Full[T]:
    value: T
    count: int32
    invariant count > 0

class Cat:
    pub age: int32 = 1

"""


def _found(tmp_path: Path, function: str) -> list[tuple[str, str, str | None]]:
    findings = verify(*analyze(tmp_path, TYPES + function)).findings
    return [(item.code, item.message, item.note) for item in findings]  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "function",
    [
        # What the types of the fields and the invariant say of a record that comes from somewhere.
        "pure fn f(s: Span) -> int64:\n    ensures result >= 0\n    return int64(s.last) - int64(s.first)\n",
        "pure fn f(p: Point) -> int32:\n    ensures 1 <= result <= 101\n    return p.y + 1\n",
        "pure fn f(l: Line) -> bool:\n    ensures result\n    return l.span.first <= l.span.last\n",
        "pure fn f(o: Option[Span]) -> int32:\n    if o is Span:\n        assert o.first <= o.last\n    return 0\n",
        # A new one has to keep it, and a copy with other fields too.
        "pure fn f(a: int32) -> Span:\n    ensures result.first == a\n    return Span { first: a, last: max(a, 5) }\n",
        "pure fn f(s: Span) -> Span:\n    ensures result.last == s.last\n    return Span { ...s, first: min(s.first, 0) }\n",
        # The contract of a called function names the fields of its result.
        "pure fn one(p: Point) -> Point:\n    requires p.x < 9\n    ensures result == Point { ...p, x: p.x + 1 }\n"
        "    return Point { x: p.x + 1, y: p.y }\n\n"
        "pure fn f(p: Point) -> int32:\n    requires p.x == 1\n    ensures result == 3\n    return one(one(p)).x\n",
        # A loop that changes a record knows the invariant of its type.
        "pure fn f(n: int32) -> Span:\n    requires n >= 0\n    ensures result.first == 0\n"
        "    let s = Span { first: 0, last: 0 }\n    for i in 0..n:\n        invariant s.first == 0 and s.last <= i\n"
        "        s := Span { ...s, last: i + 1 }\n    return s\n",
        "pure fn f(n: int32) -> int32:\n    requires 0 <= n <= 1000\n    ensures result == n\n    let (i, t) = (0, 0)\n"
        "    loop i < n:\n        invariant t == i and 0 <= i <= n\n        decreases n - i\n        (i, t) := (i + 1, t + 1)\n"
        "    return t\n",
        "pure fn f(b: Box[int8]) -> int32:\n    ensures result <= 130\n    return int32(b.value) + 3\n",
        "pure fn f(t: tuple[int32, Small]) -> int32:\n    let (_, s) = t\n    ensures_small(s)\n    return s\n\n"
        "pure fn ensures_small(n: int32) -> None:\n    requires n <= 100\n    return None\n",
    ],
)
def test_proven(tmp_path: Path, function: str) -> None:
    assert _found(tmp_path, function) == []


@pytest.mark.parametrize(
    ("function", "message", "note"),
    [
        (
            "pure fn f(a: int32) -> Span:\n    requires a == 3\n    return Span { first: a, last: 2 }\n",
            "cannot prove that `invariant first <= last` holds",
            "counterexample: a = 3",
        ),
        (
            "pure fn f(p: Point, t: tuple[bool, tuple[int8]]) -> bool:\n"
            "    ensures result or p != Point { x: 7, y: 9 }\n    return t != (true, (int8(4),))\n",
            "cannot prove that `ensures result or p != Point { x: 7, y: 9 }` holds",
            "counterexample: p = Point { x: 7, y: 9 }, t = (true, (4,))",
        ),
        (
            "pure fn f(p: Point) -> int32:\n    requires p.y == 1\n    let q = p\n    p := Point { x: 2147483647 }\n"
            "    return q.y + p.x\n",
            "cannot prove that this sum fits int32",
            None,
        ),
    ],
)
def test_not_proven(tmp_path: Path, function: str, message: str, note: str | None) -> None:
    ((code, said, shown),) = _found(tmp_path, function)
    assert (code, said) == ("E0425", message)
    assert note is None or shown == note


@pytest.mark.parametrize(
    ("function", "reason"),
    [
        ("pure fn f(b: Full[int32]) -> int32:\n    return b.count\n", "the invariant of Full[int32]"),
        ("pure fn f(l: Line) -> bool:\n    return l == l\n", "a comparison of values that hold a float64"),
        ("pure fn f(c: Cat) -> int32:\n    return c.age\n", "a value of type Cat"),
        ("pure fn f(b: Box[Cat]) -> bool:\n    let c = b.clone()\n    return true\n", "the call of 'clone'"),
        ("pure fn f(p: Point) -> bool:\n    return p.equals(p)\n", "the call of 'equals'"),
    ],
)
def test_not_modelled(tmp_path: Path, function: str, reason: str) -> None:
    ((code, message, _),) = _found(tmp_path, function)
    assert (code, message) == ("E0427", f"'f' is not verified: it uses {reason}")


def test_a_record_of_another_module(tmp_path: Path) -> None:
    (tmp_path / "shapes.sl").write_text(
        "export record Span:\n    first: int32\n    last: int32 = 9\n    invariant first <= last\n\n"
        "export pure fn wide(s: Span) -> Span:\n    ensures result.last == s.last\n    return s\n"
    )
    source = """from shapes import Span, wide

pure fn f(s: Span) -> int32:
    ensures result <= s.last
    return wide(s).first

pure fn g(n: int32) -> Span:
    return Span { first: n }
"""
    (found,) = verify(*analyze(tmp_path, source)).findings
    assert (found.code, found.line) == ("E0425", 8)  # type: ignore[attr-defined]
    assert found.message == "cannot prove that `invariant first <= last` holds"  # type: ignore[attr-defined]
