"""Which checks `--verify=remove` takes out of a function.

Coverage program: docs/examples/04-expert/32-static-verification.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.parser.schema import ASTType
from src.verification import Request, verify
from src.verification.program import nodes_of
from tests.verification.programs import analyze
from tests.verification.solver import needs_z3

pytestmark = needs_z3


def _removed(tmp_path: Path, source: str) -> dict[int, set[str]]:
    """The checks that are not needed, by their lines."""
    graph, analyses = analyze(tmp_path, source)
    report = verify(graph, analyses, Request(removes=True))
    found: dict[int, set[str]] = {}
    marked = 0
    for item in analyses[graph.root_name]["body"]:
        for node in nodes_of(item):
            for trap in node.metadata.get("proven_traps", ()):
                found.setdefault(node.token.line, set()).add(trap)
                marked += 1
            # The clauses go too, and tests/verification/test_removed_contracts.py is about them.
            marked += "proven_check" in node.metadata and node.type == ASTType.ASSERT_STATEMENT
            marked += str(node.value).endswith("$contract$proven") and node.type == ASTType.CALL_EXPRESSION
    assert report.removed == marked
    return found


@pytest.mark.parametrize(
    ("source", "removed"),
    [
        (
            "pure fn f(a: int32, b: int32) -> int32:\n    requires 0 <= a < 9 and 0 < b < 9\n    let c = a + b\n"
            "    c *= 2\n    c //= b\n    return (c << 2) % b\n",
            {3: {"overflow"}, 4: {"overflow"}, 5: {"zero", "quotient"}, 6: {"zero", "shift"}},
        ),
        # What fits because of its types alone.
        ("pure fn f(a: int32) -> int64:\n    return int64(a) * int64(a)\n", {2: {"overflow"}}),
        # A check that stays stops the program, but nothing may rest on that.
        ("pure fn f(a: int32) -> int32:\n    assert a > 0\n    return 9 // a\n", {3: {"quotient"}}),
        (
            "pure fn f(a: int32) -> int32:\n    let b = a + 1\n    assert b > a\n    let c = b - 1\n    return c\n",
            {},
        ),
        # Also over more than one step: the second fact has a proof only by the first one.
        (
            "pure fn f(a: int32) -> int32:\n    assert a > 5\n    assert a > 4\n    return 9 % a\n",
            {},
        ),
        # An invariant that is not proven is no fact either.
        (
            "pure fn f(n: int32) -> int32:\n    let i = 1\n    loop i < 9:\n        invariant i > 0\n        i := n % i\n"
            "    return i\n",
            {},
        ),
        (
            "pure fn f(n: int32) -> int32:\n    let i = 1\n    loop i < 9:\n        invariant 0 < i < 99\n"
            "        i := n % i + 1\n    return i\n",
            {5: {"zero", "overflow"}},
        ),
        # The code of a called function has other callers.
        (
            "fn half(a: int32, b: int32) -> int32:\n    return a // b\n\npure fn f(a: int32) -> int32:\n"
            "    return half(a, 2)\n",
            {},
        ),
        # So has the condition of a type, also of one whose name ends as the name of the function.
        (
            "type a__f = int32 where 100 // value > 1\n\npure fn f(x: int32) -> int32:\n    requires x > 0\n"
            "    return int32(a__f(x))\n",
            {},
        ),
        (
            "pure fn a__f(x: int32) -> int32:\n    return 9 // x\n\npure fn f(x: int32) -> int32:\n    requires x > 0\n"
            "    return a__f(x)\n",
            {2: {"quotient"}},
        ),
        # Its contract is a fact, because its checks stay.
        (
            "pure fn up(a: int32) -> int32:\n    requires a < 9\n    ensures result > 0\n    return a - 9\n\n"
            "pure fn f(a: int32) -> int32:\n    requires 0 < a < 9\n    return 9 % up(a)\n",
            {8: {"zero"}},
        ),
        # Everything follows from a contradiction, so it removes nothing.
        ("pure fn f(a: int32) -> int32:\n    requires a > 0 and a < 0\n    return a + 1\n", {}),
        # A condition is code too, and one that is not verified keeps its checks.
        ("pure fn f(a: int32) -> int32:\n    requires a // 2 > 0\n    return 1\n", {2: {"zero", "quotient"}}),
        ("pure fn f(a: int32, s: string) -> int32:\n    requires a > 0\n    return 9 // a + int32(s.len())\n", {}),
    ],
)
def test_the_checks_that_are_not_needed(tmp_path: Path, source: str, removed: dict[int, set[str]]) -> None:
    assert _removed(tmp_path, source) == removed


def test_nothing_is_removed_without_being_asked(tmp_path: Path) -> None:
    graph, analyses = analyze(tmp_path, "pure fn f(a: int32) -> int32:\n    return a % 7\n")
    report = verify(graph, analyses)
    assert (report.proven, report.removed) == (1, None)
    (function,) = analyses[graph.root_name]["body"]
    assert not any("proven_traps" in node.metadata for node in nodes_of(function))
