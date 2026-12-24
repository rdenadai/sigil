"""Lists and arrays in proofs.

Coverage program: docs/examples/04-expert/32a-verified-lists.sl
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.module_compiler import compile_module_graph
from src.verification import Request, verify
from tests.verification.programs import analyze
from tests.verification.solver import needs_z3

pytestmark = needs_z3

TYPES = """type Small = int32 where 0 <= value <= 100

record Bag:
    items: list[int32]

pure fn same(xs: list[int32]) -> list[int32]:
    return xs

"""
# It changes a list that other code holds, so it has no proof of its own.
TOUCH = """fn touch(xs: list[int32]) -> None:
    ensures xs.len() > 0
    xs.append(1)

"""


def _found(tmp_path: Path, function: str) -> list[tuple[str, str]]:
    source = TYPES + (TOUCH if "touch(" in function else "") + function
    findings = [(item.code, item.message) for item in verify(*analyze(tmp_path, source)).findings]  # type: ignore[attr-defined]
    if "touch(" in function:
        findings.remove(("E0427", f"'touch' is not verified: it uses {HELD}"))
    return findings


HELD = "a change of a list that other code can hold"


@pytest.mark.parametrize(
    "function",
    [
        # What the type of the elements, and a length, say of a list that comes from somewhere.
        "pure fn f(xs: list[Small]) -> int32:\n    requires xs.len() > 0\n"
        "    ensures 0 <= result <= 100\n    return xs.get(0)\n",
        "pure fn f(xs: list[int32]) -> bool:\n    ensures result\n    return len(xs) >= 0 and xs == xs\n",
        # A loop knows its elements by their index.
        "pure fn f(xs: list[int32], x: int32) -> int64:\n"
        "    ensures result == -1 or xs.get(result) == x\n    for i, y in xs:\n        if y == x:\n"
        "            return i\n    return -1\n",
        # And what their type says.
        "pure fn f(xs: list[Small]) -> int64:\n    ensures result >= 0\n    let sum: int64 = 0\n"
        "    for x in xs:\n        invariant 0 <= sum <= 1000000\n"
        "        sum := sum > 999000 ? 1000000 : sum + int64(int32(x))\n    return sum\n",
        # A list that a function fills.
        "pure fn f(n: int32) -> list[int32]:\n    requires n >= 0\n"
        "    ensures result.len() == int64(n)\n    let made: list[int32] = []\n    for i in 0..n:\n"
        "        invariant made.len() == int64(i)\n        made.append(i)\n    return made\n",
        # Something that holds for each element holds for the ones that are read.
        "pure fn f(xs: list[int32], ys: list[int32]) -> int32:\n    requires xs == ys and xs.len() > 2\n"
        "    ensures result == 0\n    return xs.get(2) ^ ys.get(2)\n",
        "pure fn f(xs: list[int32]) -> int32:\n    requires 7 not in xs and xs.len() > 3\n"
        "    ensures result != 7\n    return xs.get(3)\n",
        # A pure function gives equal lists for the same arguments, which are two objects.
        "pure fn mk(n: int32) -> list[int32]:\n    ensures result.len() == 1\n    return [n]\n\n"
        "pure fn f(n: int32) -> bool:\n    ensures result\n    if n > 0:\n        return mk(3) == mk(3)\n"
        "    let a = mk(3)\n    return a == mk(3) and a.get(0) == mk(3).get(0)\n",
        # An array has a length in its type.
        "pure fn f(a: array[int32, 3], i: int32) -> int32:\n    requires 0 <= i < 3\n    return a.get(i)\n",
        # Two names for one array.
        "pure fn f(x: int32) -> int32:\n    ensures result == 5\n    let a = ![1, x]\n    let b = a\n"
        "    b.set(0, 5)\n    return a.get(0)\n",
        "pure fn f(b: Bag) -> int32:\n    requires b.items.len() > 0\n"
        "    ensures result == b.items.get(0)\n    return b.items.get(0)\n",
        "fn f(xs: list[int32]) -> int32:\n    requires xs.len() > 1\n    let n = xs.get(1)\n    return n\n",
        # After a call only its contract is known of a list.
        "fn f(xs: list[int32]) -> int32:\n    requires xs.len() == 0\n    touch(xs)\n    return xs.get(0)\n",
        "pure fn f(xs: list[int32]) -> int64:\n    let i: int64 = 0\n    loop i < xs.len():\n"
        "        invariant 0 <= i <= xs.len()\n        decreases xs.len() - i\n"
        "        assert xs.get(i) == xs.get(i)\n        i += 1\n    return i\n",
        # Copies.
        "pure fn f(xs: list[int32]) -> int32:\n    let ys = [1, ...xs, 2]\n"
        "    assert ys.len() == xs.len() + 2\n    assert ys.get(0) == 1 and ys.get(ys.len() - 1) == 2\n"
        "    return 0\n",
        "pure fn f(xs: list[int32]) -> int32:\n    requires xs.len() > 0\n    let ys = xs.clone()\n"
        "    ys.set(0, 3)\n    ensures_ok(ys)\n    return ys.get(0)\n"
        "pure fn ensures_ok(ys: list[int32]) -> None:\n    return None\n",
    ],
)
def test_proven(tmp_path: Path, function: str) -> None:
    assert _found(tmp_path, function) == []


@pytest.mark.parametrize(
    ("function", "what"),
    [
        (
            "pure fn f(xs: list[int32], i: int64) -> int32:\n    requires i <= xs.len()\n    return xs.get(i)\n",
            "this index is inside of the sequence",
        ),
        (
            "fn f(xs: list[int32]) -> int32:\n    requires xs.len() == 1\n    touch(xs)\n"
            "    assert xs.len() == 1\n    return 0\n",
            "`assert xs.len() == 1` holds",
        ),
        (
            "fn f(q: int32) -> int32:\n    requires q > 0\n    let xs = [1]\n    touch(xs)\n"
            "    assert xs.get(0) == 1\n    return 0\n",
            "`assert xs.get(0) == 1` holds",
        ),
        (
            "fn f(q: int32) -> int32:\n    requires q > 0\n    let xs = [1]\n    let ys = same(xs)\n"
            "    ys.append(2)\n    assert xs.len() == 1\n    return 0\n",
            "`assert xs.len() == 1` holds",
        ),
        (
            "fn f(q: int32) -> int32:\n    requires q > 0\n    let xs = [1]\n    let ys = same(xs)\n"
            "    xs.append(2)\n    assert ys.len() == 1\n    return 0\n",
            "`assert ys.len() == 1` holds",
        ),
        (
            "fn f(q: int32, n: int32) -> int32:\n    requires q > 0\n    let xs = [1]\n    for i in 0..n:\n"
            "        xs.append(i)\n    assert xs.len() == 1\n    return 0\n",
            "`assert xs.len() == 1` holds",
        ),
        (
            "fn f(xs: list[int32]) -> int32:\n    requires xs.len() == 1\n    for i in 0..3:\n"
            "        touch(xs)\n    assert xs.len() == 1\n    return 0\n",
            "`assert xs.len() == 1` holds",
        ),
        (
            "pure fn f(xs: list[int32], ys: list[int32]) -> int32:\n    requires xs != ys\n"
            "    ensures result == 1\n    return 0\n",
            "`ensures result == 1` holds",
        ),
        (
            "pure fn f(xs: list[int32]) -> int32:\n    requires xs.len() > 0\n"
            "    let o: Option[list[int32]] = xs.len() > 3 ? xs : None\n"
            "    return o is None ? 0 : 1 // xs.get(0)\n",
            "this divisor is not 0",
        ),
    ],
)
def test_not_proven(tmp_path: Path, function: str, what: str) -> None:
    assert _found(tmp_path, function) == [("E0425", f"cannot prove that {what}")]


@pytest.mark.parametrize(
    ("function", "reason"),
    [
        (
            "fn f(q: int32, xs: list[int32]) -> None:\n    requires q > 0\n    xs.append(1)\n",
            HELD,
        ),
        (
            "fn f(q: int32, xs: list[int32]) -> None:\n    requires q > 0\n    let ys = xs\n    ys.set(0, 1)\n",
            HELD,
        ),
        (
            "fn f(q: int32) -> int32:\n    requires q > 0\n    let xs = [1]\n    touch(xs)\n"
            "    xs.append(1)\n    return 0\n",
            HELD,
        ),
        (
            "fn f(q: int32) -> int32:\n    requires q > 0\n    let xs = [1]\n    let m = [xs]\n"
            "    m.get(0).append(1)\n    assert xs.len() == 1\n    return 0\n",
            "the call of 'append'",
        ),
        (
            "fn f(q: int32) -> int32:\n    requires q > 0\n    let xs = [1]\n    let m = [xs]\n"
            "    xs.append(1)\n    return 0\n",
            HELD,
        ),
        (
            "fn f(q: int32, on: bool) -> int32:\n    requires q > 0\n    let xs = [1]\n    let ys = [2]\n"
            "    let zs = on ? xs : ys\n    zs.append(1)\n    assert xs.len() == 1\n    return 0\n",
            HELD,
        ),
        (
            "fn f(q: int32, on: bool) -> int32:\n    requires q > 0\n    let xs = [1]\n    let ys = [2]\n"
            "    let zs = on ? xs : ys\n    xs.append(1)\n    assert zs.len() == 1\n    return 0\n",
            HELD,
        ),
        (
            "fn f(q: int32) -> int32:\n    requires q > 0\n    let xs = [1]\n"
            "    let add = lambda => xs.append(1)\n    add()\n    assert xs.len() == 1\n    return 0\n",
            "a value of type <lambda>",
        ),
        (
            "fn f(q: int32) -> int32:\n    requires q > 0\n    let xs = [1]\n    for i in 0..3:\n"
            "        touch(xs)\n    assert xs.len() == 1\n    return 0\n",
            "a loop that gives a list to other code",
        ),
        (
            "fn f(q: int32) -> int32:\n    requires q > 0\n    let xs = [1]\n    let ys = [2]\n"
            "    for i in 0..3:\n        xs := ys\n    return 0\n",
            "a loop that gives a variable another list",
        ),
        (
            "pure fn f(q: int32, xs: list[float64]) -> float64:\n    requires q > 0\n    return xs.get(0)\n",
            "a value of type float64",
        ),
    ],
)
def test_not_modelled(tmp_path: Path, function: str, reason: str) -> None:
    assert _found(tmp_path, function) == [("E0427", f"'f' is not verified: it uses {reason}")]


def test_a_loop_over_a_list_that_grows_may_not_end(tmp_path: Path) -> None:
    source = "pure fn f() -> int32:\n    ensures result == 1\n    let xs = [1]\n    for x in xs:\n        xs.append(x)\n    return 1\n"
    report = verify(*analyze(tmp_path, source), Request(removes=True))
    assert (report.findings, report.partial, report.removed) == ([], 1, 0)


def test_a_counterexample_shows_a_list(tmp_path: Path) -> None:
    source = (
        "pure fn f(xs: list[int32]) -> int32:\n    requires xs.len() == 2 and xs.get(0) == 7\n"
        "    ensures result == 7 or xs.get(1) != 4\n    return xs.get(1)\n"
    )
    (found,) = verify(*analyze(tmp_path, source)).findings
    assert found.note == "counterexample: xs = [7, 4]"  # type: ignore[attr-defined]


def test_only_a_proven_index_check_goes(tmp_path: Path) -> None:
    source = (
        "pure fn f(xs: list[int32]) -> int32:\n    if xs.len() > 1:\n        return xs.get(1)\n    return xs.get(0)\n"
    )
    graph, analyses = analyze(tmp_path, source)
    assert verify(graph, analyses, Request(removes=True)).removed == 1
    code = compile_module_graph(graph, analyses)
    assert len(re.findall(r"call [^\n]*\.sigil\.list\.get\.int32", code)) == 2
    assert code.count('c"list.get') == 1
