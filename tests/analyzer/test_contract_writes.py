"""A clause of a contract changes no variable, for docs/examples/04-expert/30-contracts.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import analyze
from tests.analyzer.test_contracts import found

REJECTED = {
    "requires": (
        "fn f(x: int32) -> int32:\n    requires (x := 5) > 0\n    return x\n",
        (2, "The `requires` clause of 'f' must be pure but changes the variable 'x'"),
    ),
    "ensures": (
        "fn f(x: int32) -> int32:\n    ensures (x += 5) > 0\n    return x\n",
        (2, "The `ensures` clause of 'f' must be pure but changes the variable 'x'"),
    ),
    "a-step": (
        "fn f(x: int32) -> int32:\n    ensures result > 0 and max(1, x++) > 0\n    return x\n",
        (2, "The `ensures` clause of 'f' must be pure but changes the variable 'x'"),
    ),
    "method": (
        "class C:\n    fn f(self, x: int32) -> int32:\n        requires (x := 5) > 0\n        return x\n",
        (3, "The `requires` clause of 'C.f' must be pure but changes the variable 'x'"),
    ),
    "record": (
        "record R:\n    a: int32\n    invariant (a := 3) > 1\n",
        (3, "The `invariant` clause of 'R' must be pure but changes the variable 'a'"),
    ),
    "type": (
        "type P = int32 where (value := 5) > 0\n",
        (1, "The `where` clause of 'P' must be pure but changes the variable 'value'"),
    ),
    "recursion": (
        "fn f(x: int32) -> int32:\n    decreases (x := x - 1)\n    return x < 0 ? 0 : f(x - 1)\n",
        (2, "The `decreases` clause of 'f' must be pure but changes the variable 'x'"),
    ),
    "loop-invariant": (
        "fn f(n: int32) -> int32:\n    let i = 0\n    let k = 0\n    loop i < n:\n"
        "        invariant (k := i) >= 0\n        i += 1\n    return k\n",
        (5, "The `invariant` clause of 'loop' must be pure but changes the variable 'k'"),
    ),
    "loop-decreases": (
        "fn f(n: int32) -> int32:\n    let i = 0\n    let k = 0\n    loop i < n:\n"
        "        decreases (k := max(n, i) - i)\n        i += 1\n    return k\n",
        (5, "The `decreases` clause of 'loop' must be pure but changes the variable 'k'"),
    ),
}


@pytest.mark.parametrize(("source", "error"), REJECTED.values(), ids=REJECTED)
def test_a_clause_changes_no_variable(tmp_path: Path, source: str, error: tuple[int, str]) -> None:
    assert found(tmp_path, source) == [("E0392", *error)]


def test_a_lambda_in_a_clause_cannot_change_a_variable_around_it(tmp_path: Path) -> None:
    source = (
        "pure fn run(f: Callable[int32, int32] & {}, n: int32) -> int32:\n    return f(n)\n"
        "fn f(x: int32) -> int32:\n    requires run(lambda y => (x := y), 3) > 0\n    return x\n"
    )
    assert found(tmp_path, source) == [("E0366", 4, "Cannot assign to captured variable 'x'")]


def test_an_assert_and_a_lambda_change_their_own_variables(tmp_path: Path) -> None:
    source = (
        "pure fn run(f: Callable[int32, int32] & {}, n: int32) -> int32:\n    return f(n)\n"
        "fn f(x: int32) -> int32:\n    requires run(lambda y => (y := y + 1), x) > 0\n"
        "    let k = 0\n    assert (k := x) == x\n    return k\n"
    )
    analyze(tmp_path, source)
