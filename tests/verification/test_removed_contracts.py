"""Which clauses of contracts `--verify=remove` takes out, and which calls run a function without its `requires`.

Coverage program: docs/examples/04-expert/30c-recursion-contracts.sl
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.module_compiler import compile_module_graph
from src.verification import Request, verify
from src.verification.program import nodes_of
from tests.verification.programs import analyze
from tests.verification.solver import needs_z3

pytestmark = needs_z3


def _removed(tmp_path: Path, source: str) -> tuple[list[str], str]:
    """The removed clauses, and the calls without a check of `requires`, by their lines; and the code of the program."""
    graph, analyses = analyze(tmp_path, source)
    verify(graph, analyses, Request(removes=True))
    found = set()
    for item in analyses[graph.root_name]["body"]:
        for node in nodes_of(item):
            if "proven_check" in node.metadata and "source_text" in node.metadata.get("contract", node).metadata:
                text = node.metadata.get("contract", node).metadata["source_text"]
                found.add(f"{node.token.line}: {text}")
            if str(node.value).endswith("$contract$proven") and node.token is not None:
                found.add(f"{node.token.line}: call")
            if str(node.value).endswith("$contract$kept") and item.value.name.endswith("$contract$body"):
                found.add(f"{node.token.line}: call")
    return sorted(found), compile_module_graph(graph, analyses)


HALF = "pure fn half(n: int32) -> int32:\n    requires n >= 0\n    ensures 0 <= result <= n\n    return n // 2\n\n"
WRONG = "pure fn wrong(n: int32) -> int32:\n    ensures result > 0\n    return n\n\n"


@pytest.mark.parametrize(
    ("source", "removed", "kept"),
    [
        # Each call goes its own way, and the function keeps its check for all the others.
        (
            HALF + "fn main() -> None:\n    let n = int32(input())\n    print(half(3))\n    print(half(n))\n",
            ["3: ensures 0 <= result <= n"],
            ["requires n >= 0"],
        ),
        (
            HALF + "pure fn f(n: int32) -> int32:\n    requires n > 0\n    return half(n) + half(n - 2)\n",
            ["3: ensures 0 <= result <= n", "8: call"],
            ["requires n >= 0", "requires n > 0"],
        ),
        # The proof that `result` is not negative rests on a check that stays.
        (
            WRONG + "pure fn f(n: int32) -> int32:\n    ensures result >= 0\n    return wrong(n)\n",
            ["6: ensures result >= 0"],
            ["ensures result > 0"],
        ),
        # The clause itself can stop, in a function without a proof.
        (
            WRONG + "pure fn f(n: int32) -> int32:\n    ensures wrong(n) > 0\n    return n\n",
            [],
            ["ensures result > 0", "ensures wrong(n) > 0"],
        ),
        # Also when only the function that it calls has no proof.
        (
            WRONG + "pure fn g(n: int32) -> int32:\n    ensures result > 0\n    return wrong(n)\n\n"
            "pure fn f(n: int32) -> int32:\n    ensures g(n) > 0\n    return n\n",
            ["6: ensures result > 0"],
            ["ensures g(n) > 0", "ensures result > 0"],
        ),
        # And when its proof counts only if a loop ends.
        (
            "pure fn slow(n: int32) -> int32:\n    ensures result == 1\n    let i = n\n    loop i != 0:\n"
            "        invariant true\n        i := 0\n    return 1\n\n"
            "pure fn f(n: int32) -> int32:\n    requires n > 0\n    ensures result == 1\n    return slow(n)\n",
            [],
            ["ensures result == 1", "invariant true"],
        ),
        # Everything follows from a contradiction.
        (
            HALF + "pure fn f(n: int32) -> int32:\n    requires n > 0 and n < 0\n    ensures result == 9\n"
            "    assert n == 4\n    return half(n)\n",
            ["3: ensures 0 <= result <= n"],
            ["ensures result == 9", "requires n >= 0"],
        ),
        # A clause that calls a function stays, also at a call where it is proven.
        (
            HALF
            + "pure fn g(n: int32) -> int32:\n    requires max(n, 0) == n\n    ensures half(3) >= 0\n    return n\n\n"
            "pure fn f(n: int32) -> int32:\n    requires n > 0\n    return g(n)\n",
            ["3: ensures 0 <= result <= n", "8: call"],
            ["requires max(n, 0) == n", "ensures half(3) >= 0"],
        ),
        (
            "type Large = int32 where max(value, 9) == value\n\npure fn f(n: int32) -> int32:\n    requires n > 9\n"
            "    let a = Large(n)\n    return 1\n",
            [],
            ["Large requires max(value, 9) == value"],
        ),
        # A fact that has no proof itself is no reason to remove another check.
        (
            HALF + "pure fn f(n: int32) -> int32:\n    assert n > 5\n    assert n > 4\n    return half(n)\n",
            ["3: ensures 0 <= result <= n"],
            [],
        ),
        (
            "pure fn f(n: int32) -> int32:\n    requires n > 0\n    let i = n\n    loop i > 0:\n"
            "        invariant i >= 0\n        invariant i != 7\n        decreases i\n        i -= 1\n    return i\n",
            ["5: invariant i >= 0", "7: decreases i"],
            ["invariant i != 7"],
        ),
        (
            "pure fn f(n: int32) -> int32:\n    requires n >= 0\n    decreases n\n    return n == 0 ? 0 : f(n - 1)\n",
            ["3: decreases n", "4: call"],
            ["requires n >= 0"],
        ),
        # The value stays at least 0, and does not always get smaller.
        (
            "pure fn f(n: int32, by: int32) -> int32:\n    requires 0 <= by <= n\n    decreases n\n"
            "    return n < 9 ? 0 : f(n - by, 0)\n",
            ["3: decreases n"],
            ["decreases n: the value did not get smaller"],
        ),
        (
            "type Small = int32 where value < 9\n\npure fn f(n: int32) -> int32:\n    requires n < 5\n"
            "    let a = Small(n)\n    let b = Small(n + 3)\n    let c = Small(n + 9)\n    return 1\n",
            ["5: call", "6: call"],
            ["Small requires value < 9"],
        ),
    ],
)
def test_only_a_proven_clause_goes(tmp_path: Path, source: str, removed: list[str], kept: list[str]) -> None:
    found, code = _removed(tmp_path, source)
    assert found == removed
    for text in kept:
        assert text in code
    # What was removed at every place has no text left.
    for text in removed:
        clause = text.partition(": ")[2]
        assert clause == "call" or clause in kept or f'"{clause}\\0A' not in code


def test_a_function_that_is_a_value_keeps_its_requires(tmp_path: Path) -> None:
    source = (
        HALF + "fn main() -> None:\n    let f = half\n    print(f(-1))\n\n"
        "pure fn g(n: int32) -> int32:\n    requires n == 2\n    return half(n)\n"
    )
    found, code = _removed(tmp_path, source)
    assert "12: call" in found
    assert "requires n >= 0" in code


def test_an_assert_that_runs_a_function_still_runs_it(tmp_path: Path) -> None:
    source = (
        "fn noisy(n: int32) -> bool:\n    print(n)\n    return true\n\n"
        "fn f(n: int32) -> int32:\n    requires n > 0\n    assert noisy(n)\n    assert n != 0\n    return n\n"
    )
    found, code = _removed(tmp_path, source)
    assert found == ["7: assert noisy(n)", "8: assert n != 0"]
    found_body = re.search(r'define i32 @"\S*f\$contract\$body".*?\n}', code, re.DOTALL)
    assert found_body is not None
    body = found_body[0]
    assert "noisy" in body and "assert_fail" not in body


@pytest.mark.parametrize(
    ("clauses", "removed"),
    [
        (
            "invariant (k := i) >= 0\n        invariant i >= 0\n        decreases n - i",
            ["6: invariant i >= 0", "7: decreases n - i"],
        ),
        ("invariant i >= 0\n        decreases (k := max(n, i) - i)", ["5: invariant i >= 0"]),
        ("invariant i >= 0\n        decreases max(n, i) - i", ["5: invariant i >= 0"]),
    ],
)
def test_a_clause_that_runs_something_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clauses: str, removed: list[str]
) -> None:
    # The analyzer rejects the assignment, and this guard does not rely on that.
    monkeypatch.setattr("src.analyzer.purity.check.written", lambda _: None)
    source = (
        f"pure fn f(n: int32) -> int32:\n    let i = 0\n    let k = 0\n    loop i < n:\n        {clauses}\n"
        "        i += 1\n    return k\n"
    )
    found, code = _removed(tmp_path, source)
    assert found == removed
    if len(removed) == 1:
        assert "the value did not get smaller" in code
