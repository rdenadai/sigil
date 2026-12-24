"""Random functions with contracts do the same without their proven clauses, for all their arguments.

Each one calls another function, which can call itself, and has a loop, an `assert` and a type with a condition. Most of
the clauses are plausible, so some are proven, and others stop the program for some arguments.

Coverage program: docs/examples/04-expert/30c-recursion-contracts.sl
"""

from __future__ import annotations

import re
from pathlib import Path
from random import Random

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.verification.test_exact_operations import Functions, _run_natively
from tests.verification.solver import needs_z3

pytestmark = [needs_z3, E2E_SKIP]

COUNT = 8
SOURCE = "type Small = int8 where -50 <= value <= 50\n\n"
REQUIRES = ["{0} >= 0", "{0} >= 0 and {1} > 0", "0 <= {0} <= 20", "{1} != 0", "{0} >= {1}"]
ENSURES = ["result <= x", "result >= 0", "result != 77", "0 <= result <= 20", "x > 5 or result < 9", "result >= y"]
VALUES = ["x", "y", "x // 2", "x % 7", "min(x, int8(10))", "max(x, y)", "x - y", "y == 0 ? x : x % y"]


def _helper(name: str, choose: Random) -> tuple[str, str]:
    """A function with a contract, and what it requires."""
    required = choose.choice(REQUIRES)
    lines = [f"requires {required.format('x', 'y')}", f"ensures {choose.choice(ENSURES)}"]
    value = choose.choice(VALUES)
    if choose.random() < 0.5:
        lines.append(f"decreases {choose.choice(['x', 'x', 'int32(x) + 1', 'x // 2'])}")
        following = choose.choice(["x - 1", "x - 1", "x // 2", "x - y", "x - 3"])
        lines.append(f"return x <= {choose.choice([0, 0, 3])} ? {value} : {name}({following}, {choose.choice('xy')})")
    else:
        lines.append(f"return {value}")
    return f"pure fn {name}(x: int8, y: int8) -> int8:\n    " + "\n    ".join(lines) + "\n\n", required


def _function(helper: str, required: str, choose: Random) -> str:
    guard = choose.choice([required, required, choose.choice(REQUIRES)]).format("a", "b")
    lines = [f"ensures {choose.choice(['result >= 0', 'result != 5', 'a > 0 or result == a or result > 0'])}"]
    lines += ["let c = a", f"if {guard}:", f"    c := {helper}(a, b)"]
    lines.append(f"assert {choose.choice(['c != 50', 'c <= 20 or a > 20', 'c >= 0 or a <= 0 or b < 0', 'c == c'])}")
    lines.append(f"let s = Small({choose.choice(['c % 50', 'c // 3', 'c', 'min(c, int8(50))'])})")
    lines += ["let i = 0", f"loop i < {choose.choice(['int32(c)', 'int32(s)', '9'])}:"]
    clauses = [
        "invariant 0 <= i",
        "invariant i != 40",
        "invariant i <= 128",
        "decreases 200 - i",
        "decreases int32(c) - i",
    ]
    # In the order of the list: `decreases` is one clause at most.
    picked = sorted(choose.sample(range(4), 2)) + ([4] if choose.random() < 0.3 else [])
    lines += [f"    {clauses[index]}" for index in (picked if picked[-1] < 4 or 3 not in picked else picked[:-1])]
    lines += [f"    i += {choose.choice([1, 1, 2, 7])}", f"return {choose.choice(['c', 'int8(i % 100)', 's'])}"]
    return "\n    ".join(lines)


def test_random_contracts_without_their_proven_clauses(tmp_path: Path) -> None:
    stops, with_result, removed = "", 0, 0
    for first in range(0, COUNT, 2):  # The proofs of all of them in one program take as long as a compilation may.
        others, functions = SOURCE, Functions()
        for seed in (first, first + 1):
            choose = Random(seed)
            helper, required = _helper(f"help_{seed}", choose)
            others += helper
            functions[f"random_{seed}"] = ["int8", "int8"], "int8", _function(f"help_{seed}", required, choose)
        expected, _ = _run_natively(tmp_path, functions, others=others)
        stopped = (tmp_path / "stops.txt").read_text()
        found, said = _run_natively(tmp_path, functions, "--verify=remove", "--optimize", others=others)
        assert [name for name in functions if found[name] != expected[name]] == []
        assert (tmp_path / "stops.txt").read_text() == stopped
        summary = re.search(r"removed (\d+) check\(s\)", said)
        assert summary is not None, said
        removed += int(summary[1])
        stops += stopped
        with_result += sum(any(value is not None for value in values) for values in expected.values())
    assert with_result > COUNT // 2
    # Each kind of clause stops some of them.
    for word in ("requires", "ensures", "decreases", "invariant", "Small requires"):
        assert f"violated: {word}" in stops, word
    assert removed > 6 * COUNT
