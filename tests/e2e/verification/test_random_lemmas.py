"""Random functions with random lemmas do the same without their proven checks, for all their arguments.

Many of the lemmas are false, do not end, or rest on a function without a proof. If the solver took one of them for a
fact, a check that stops the program would go.

Coverage program: docs/examples/04-expert/32c-lemmas.sl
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
VALUES = ["x", "x // 2", "x % 7", "x + 1", "x - 1", "x * 2", "max(x, int8(3))"]
ENSURES = ["result <= x", "result >= 0", "result != 5", "result > x", "result < 60"]
CLAIMS = [
    "x // 2 <= x",
    "x * x >= 0",
    "x > 0",
    "x != 9",
    "{helper}(x) >= 0",
    "{helper}(x) != 5",
    "{helper}(x) <= x",
    "{helper}(x) == {value}",
    "x % 7 < 7 and x >= 0",
    # The solver has no translation of an order of strings.
    "x > 3 and 'a' < 'b'",
]
REQUIRES = ["x >= 0", "0 <= x <= 50", "x > 0 and x < 0", "x != 9", "x > 3"]


def _helper(name: str, choose: Random) -> tuple[str, str]:
    """A function with a contract that it may not keep, and what it returns."""
    value = choose.choice(VALUES)
    lines = [f"requires {choose.choice(['x >= 0', '0 <= x <= 50', 'true'])}"]
    lines.append(f"ensures {choose.choice(ENSURES)}")
    if choose.random() < 0.4:
        lines += ["decreases x", f"return x <= 0 ? 0 : min(int8(90), {name}(x - 1)) + int8({choose.choice([0, 1])})"]
    else:
        lines.append(f"return {value}")
    return f"pure fn {name}(x: int8) -> int8:\n    " + "\n    ".join(lines) + "\n\n", value


def _lemmas(names: list[str], helper: str, value: str, choose: Random) -> str:
    """Lemmas that can call themselves and each other."""
    made = ""
    measured = choose.random() < 0.6
    for name in names:
        claim = choose.choice(CLAIMS).format(helper=helper, value=value)
        called = choose.choice([name, name, names[0], names[-1]])
        argument = choose.choice(["x - 1", "x - 1", "x", "x // 2"])
        is_group = called != name
        lines = [f"requires {choose.choice(REQUIRES)}"] if choose.random() < 0.8 else []
        lines.append(f"ensures {claim}")
        body = [f"if x > {choose.choice([0, 1])}:", f"    {called}({argument})"]
        if choose.random() < 0.3:
            body = ["return"]
        elif measured and not is_group:
            lines.append("decreases x")
        made += f"lemma fn {name}(x: int8) -> None:\n    " + "\n    ".join([*lines, *body]) + "\n\n"
    return made


def _function(names: list[str], helper: str, choose: Random) -> str:
    def call() -> str:
        argument = choose.choice(["a", "a", "b", "a // 2", "a + 1", f"{helper}(a)", "10 // b"])
        return f"{choose.choice(names)}({argument})"

    lines = [f"ensures {choose.choice(['result >= 0', 'result != 5', 'result > 0', 'result <= a'])}", call()]
    lines += ["let c = a", f"if {choose.choice(['a > 0', 'a >= 0 and a < 50', 'b != 0', 'true'])}:", f"    {call()}"]
    lines += [
        f"    c := {helper}(a)",
        f"    {call()}",
        f"assert {choose.choice(['c != 5', 'c >= 0', 'c <= a', 'a > 0'])}",
    ]
    lines += [call(), f"let d = {choose.choice(['10 // a', 'c + 1', 'c * 2', '100 % (a + 1)'])}"]
    return "\n    ".join([*lines, f"return {choose.choice(['c', 'int8(d % 100)', 'a'])}"])


def _program(seed: int) -> tuple[str, str]:
    """The functions and lemmas around a random function, and its body."""
    choose = Random(seed)
    helper, value = _helper(f"help_{seed}", choose)
    names = [f"first_{seed}", f"second_{seed}"]
    lemmas = _lemmas(names, f"help_{seed}", value, choose)
    return helper + lemmas, _function(names, f"help_{seed}", choose)


def test_random_lemmas_remove_no_check_that_is_needed(tmp_path: Path) -> None:
    removed, stopped = 0, 0
    for first in range(0, COUNT, 2):
        others, functions = "", Functions()
        for seed in (first, first + 1):
            around, body = _program(seed)
            others += around
            functions[f"random_{seed}"] = ["int8", "int8"], "int8", body
        expected, _ = _run_natively(tmp_path, functions, others=others)
        stops = (tmp_path / "stops.txt").read_text()
        found, said = _run_natively(tmp_path, functions, "--verify=remove", others=others)
        assert [name for name in functions if found[name] != expected[name]] == []
        assert (tmp_path / "stops.txt").read_text() == stops
        summary = re.search(r"removed (\d+) check\(s\)", said)
        assert summary is not None, said
        removed += int(summary[1])
        stopped += bool(stops)
    assert stopped == COUNT // 2
    assert removed > COUNT
