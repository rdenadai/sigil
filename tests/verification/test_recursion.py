"""What verification knows of a function that calls itself.

Coverage program: docs/examples/04-expert/30c-recursion-contracts.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.analyzer.types import INT8
from src.verification import Report, verify
from src.verification.script import Script
from src.verification.solver import ask, find_solver, question
from tests.verification.programs import analyze
from tests.verification.solver import needs_z3

pytestmark = needs_z3


def _verify(tmp_path: Path, source: str) -> Report:
    return verify(*analyze(tmp_path, source))


def test_every_function_of_the_example_ends(tmp_path: Path) -> None:
    source = Path(__file__).parents[2].joinpath("docs/examples/04-expert/30c-recursion-contracts.sl").read_text()
    report = _verify(tmp_path, source)
    assert (report.findings, report.summary) == ([], "verified 5 function(s), 0 not proven, 0 not verified")


@pytest.mark.parametrize(
    ("source", "messages"),
    [
        (
            "pure fn up(n: int32) -> int32:\n    decreases n\n    return n > 5 ? 0 : up(n + 1)\n",
            [
                ("cannot prove that the value of `decreases n` is at least 0", 2),
                ("cannot prove that the value of `decreases n` gets smaller in this call", 3),
            ],
        ),
        (
            "pure fn low(n: int32) -> int32:\n    requires n >= 0\n    decreases n\n    return n == 0 ? 0 : low(n - 2)\n",
            [("cannot prove that `requires n >= 0` holds", 4)],
        ),
        (
            "pure fn wrong(n: int32) -> int32:\n    requires n >= 0\n    ensures result == 1\n    decreases n\n"
            "    return n == 0 ? 0 : wrong(n - 1)\n",
            [("cannot prove that `ensures result == 1` holds", 3)],
        ),
        # The measure can stop the program too.
        (
            "pure fn large(n: int32) -> int32:\n    requires n >= 0\n    decreases n * 2\n"
            "    return n == 0 ? 0 : large(n - 1)\n",
            [("cannot prove that this product fits int32", 3)],
        ),
        # Only its contract is known of the call, and this function has none.
        (
            "pure fn fact(n: int32) -> int32:\n    if n < 1:\n        return 1\n    return n * fact(n - 1)\n",
            [("cannot prove that this product fits int32", 4)],
        ),
        # A condition cannot rest on a call that nothing shows to end.
        (
            "pure fn sum(n: int32) -> int64:\n    requires n >= 0\n    ensures n == 0 or result == int64(n) + sum(n - 1)\n"
            "    decreases n\n    return n == 0 ? 0 : int64(n) + sum(n - 1)\n",
            [("'sum' is not verified: it uses 'sum' in a condition, which may not end", 5)],
        ),
        # `false` would follow from the call.
        (
            "pure fn never(n: int32) -> int32:\n    ensures result > n and result < n\n    return never(n)\n",
            [("the contract of 'never' promises what no value can keep, so everything would follow from it", 3)],
        ),
    ],
)
def test_what_is_wrong_with_a_recursion(tmp_path: Path, source: str, messages: list[tuple[str, int]]) -> None:
    report = _verify(tmp_path, source)
    assert [(finding.message, finding.line) for finding in report.findings] == messages


@pytest.mark.parametrize(
    ("source", "partial"),
    [
        # Nothing shows that it ends, so it could "prove" anything.
        ("pure fn f(n: int32) -> int32:\n    ensures result == 7\n    return f(n)\n", True),
        ("pure fn f(n: int32) -> int32:\n    ensures result == 7\n    return g(n)\n"
         "pure fn g(n: int32) -> int32:\n    ensures result == 7\n    return f(n)\n", True),
        ("pure fn f(n: int32) -> int32:\n    requires n >= 0\n    decreases n\n    return n == 0 ? 0 : f(n - 1)\n", False),
        # The measure says nothing of a loop next to the call.
        ("pure fn f(n: int32) -> int32:\n    requires n >= 0\n    decreases n\n    loop n == 9:\n        assert true\n"
         "    return n == 0 ? 0 : f(n - 1)\n", True),
        # Its clause starts the function without a value to compare with.
        ("pure fn f(n: int32) -> bool:\n    requires n >= 0 and g(n)\n    decreases n\n    return n == 0 or f(n - 1)\n"
         "pure fn g(n: int32) -> bool:\n    ensures result\n    return n < 0 or true\n", False),
    ],
)  # fmt: skip
def test_only_a_measure_shows_that_a_recursion_ends(tmp_path: Path, source: str, partial: bool) -> None:
    source += "pure fn uses(n: int32) -> int32:\n    requires n == 2\n    let x = f(n)\n    return n\n"
    report = _verify(tmp_path, source)
    assert report.findings == []
    count = source.count("pure fn")
    end = f" ({count} only if they end)" if partial else ""
    assert report.summary == f"verified {count} function(s){end}, 0 not proven, 0 not verified"


def test_a_pure_function_gives_the_same_result_in_every_call(tmp_path: Path) -> None:
    source = """pure fn f(n: int32) -> int32:
    requires n >= 0
    ensures 0 <= result <= 1
    decreases n
    if n == 0:
        return 0
    let m = n - 1
    assert f(m) == f(m)
    return f(n - 1)

pure fn g(n: int32) -> int32:
    requires n > 0
    ensures result == 0
    return f(n) - f(n)
"""
    assert _verify(tmp_path, source).findings == []


def test_what_is_said_of_a_remainder_is_true_of_every_remainder() -> None:
    script = Script()
    script.division("%", script.declare(INT8), script.declare(INT8))
    *lines, bound = [line for line in script.lines if line]
    assert bound.startswith("(assert (ite ")
    asked = question([*lines, f"(assert (not {bound.removeprefix('(assert ')})"], [])
    assert ask(find_solver(), asked, 10_000_000).state == "unsat"


@pytest.mark.parametrize("kind", ["int32", "int64"])
def test_the_bounds_of_a_remainder_are_known(tmp_path: Path, kind: str) -> None:
    source = f"""pure fn wrap(i: {kind}, n: {kind}) -> {kind}:
    requires n != 0
    ensures n > 0 ? 0 <= result < n : n < result <= 0
    return i % n

pure fn common(a: {kind}, b: {kind}) -> {kind}:
    requires a > 0 and b > 0
    ensures result > 0
    let x = a
    let y = b
    loop y != 0:
        invariant x > 0 and y >= 0
        decreases y
        let rest = x % y
        x := y
        y := rest
    return x
"""
    assert _verify(tmp_path, source).findings == []
