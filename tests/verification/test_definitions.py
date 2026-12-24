"""A specification knows one step of the functions that it names, and equal arguments give equal results.

Coverage program: docs/examples/04-expert/32c-lemmas.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.verification import verify
from tests.verification.programs import analyze
from tests.verification.solver import needs_z3

pytestmark = needs_z3

TOTAL = """\
pure fn total(n: int32) -> int64:
    requires 0 <= n <= 1000
    ensures 0 <= result <= int64(n) * 1000
    decreases n
    return n == 0 ? 0 : int64(n) + total(n - 1)

"""


def _found(tmp_path: Path, source: str) -> list[tuple[str, int]]:
    return [(item.code, item.line) for item in verify(*analyze(tmp_path, source)).findings]


PROVEN = {
    "a-loop-that-does-the-work-of-a-recursion": """\
fn sum(n: int32) -> int64:
    requires 0 <= n <= 1000
    ensures result == total(n)
    let sum: int64 = 0
    let i: int32 = 0
    loop i < n:
        invariant 0 <= i <= n
        invariant sum == total(i)
        decreases n - i
        i := i + 1
        sum := sum + int64(i)
    return sum
""",
    "the-step-of-a-clause": """\
pure fn next(n: int32) -> int64:
    requires 1 <= n <= 1000
    ensures total(n) == int64(n) + total(n - 1)
    return 0
""",
    "equal-arguments-in-other-words": """\
pure fn same(a: int32, b: int32) -> int64:
    requires 0 <= a <= 400 and 0 <= b <= 400
    ensures result == 0
    return total(a + b) - total(b + a)
""",
    "a-function-that-is-no-recursion": """\
pure fn twice(n: int32) -> int32:
    requires 0 <= n <= 1000
    ensures result >= 0
    return n * 2
pure fn four(n: int32) -> int32:
    requires 0 <= n <= 500
    ensures result == twice(twice(n))
    return n * 4
""",
}
OPEN = {
    # In code a function is known by its contract.
    "a-result-in-code": """\
pure fn first(n: int32) -> int64:
    requires n == 1
    ensures result == 1
    return total(n)
""",
    # One step says nothing of the second one.
    "two-steps": """\
pure fn two(n: int32) -> int64:
    requires n == 2
    ensures total(n) == 3
    return 0
""",
    "a-wrong-step": """\
pure fn wrong(n: int32) -> int64:
    requires 1 <= n <= 1000
    ensures total(n) == total(n - 1)
    return 0
""",
    "other-arguments": """\
pure fn other(a: int32, b: int32) -> int64:
    requires 0 <= a <= 400 and 0 <= b <= 400
    ensures result == 0
    return total(a) - total(b)
""",
}


@pytest.mark.parametrize("source", PROVEN.values(), ids=PROVEN)
def test_the_definition_is_enough(tmp_path: Path, source: str) -> None:
    assert _found(tmp_path, TOTAL + source) == []


@pytest.mark.parametrize("source", OPEN.values(), ids=OPEN)
def test_nothing_more_is_known(tmp_path: Path, source: str) -> None:
    line = 7 + next(number for number, text in enumerate(source.splitlines()) if "ensures" in text)
    assert _found(tmp_path, TOTAL + source) == [("E0425", line)]
