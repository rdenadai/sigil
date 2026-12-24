"""Random functions with records and tuples: the model gives what the compiled program gives, or stops where it stops,
and the program without its proven checks does the same, for all their arguments.

Coverage program: docs/examples/04-expert/32-static-verification.sl
"""

from __future__ import annotations

import re
from pathlib import Path
from random import Random

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.verification.test_exact_operations import Functions, _Model, _program, _run_natively
from tests.verification.programs import analyze
from tests.verification.solver import needs_z3
from src.verification.program import Program

pytestmark = [needs_z3, E2E_SKIP]

COUNT = 8


class _Writer:
    """Statements that change numbers, a record `p` and a tuple `t`."""

    def __init__(self, seed: int) -> None:
        self.random = Random(seed)

    def number(self, depth: int = 1) -> str:
        choose = self.random.choice
        plain = choose(["a", "b", "c", "p.x", "p.y", str(self.random.randint(-9, 60))])
        if depth == 0:
            return plain
        left, right = self.number(depth - 1), self.number(depth - 1)
        return choose([plain, f"({left} {choose('+-')} {right})", f"({left} {choose(['//', '%'])} {right})"])

    def condition(self) -> str:
        left, right = self.number(0), self.number(0)
        return self.random.choice(
            [
                f"{left} < {right}",
                "p == Pair { x: b, y: a }",
                f"t == ({left}, c > 3)",
                "p.clone() != swapped(p)",
                f"(p.x, {left}) == (p.y, {right})",
            ]
        )

    def statement(self) -> str:
        first, second = self.number(), self.number(0)
        return self.random.choice(
            [
                f"c := {first}",
                f"p := Pair {{ ...p, x: {first} }}",
                f"p := Pair {{ y: {second}, x: {first} }}",
                "p := swapped(p)",
                f"t := ({first}, {self.condition()})",
                "(c, _) := t",
                f"p := {self.condition()} ? p : Pair {{ x: {second} }}",
                f"c := match (p, {second}):\n        (Pair {{ x: 3 or 7 }}, n) => n\n"
                f"        (Pair {{ y, ..._ }}, _) if y > {second} => y - 1\n        _ => {second}",
                f"let Pair {{ x: d, ..._ }} = p\n    c := d + {second}",
            ]
        )

    def function(self) -> tuple[list[str], str, str]:
        lines = ["let c = a // 3", "let p = Pair { x: b }", "let t = (a, b > a)"]
        for _ in range(3):
            lines.append(f"if {self.condition()}:\n        {self.random.choice(['p := swapped(p)', 'c := b'])}")
            lines.append(self.statement())
        lines.append(f"return {self.number()}")
        return ["int8", "int8"], "int8", "\n    ".join(lines)


def _functions() -> Functions:
    return {f"random_{seed}": _Writer(seed).function() for seed in range(COUNT)}


def test_random_functions_do_what_the_model_and_the_proofs_say(tmp_path: Path) -> None:
    functions = _functions()
    expected, _ = _run_natively(tmp_path, functions)
    assert sum(any(value is not None for value in values) for values in expected.values()) > COUNT // 2
    assert sum(None in values for values in expected.values()) > COUNT // 4
    program = Program(*analyze(tmp_path, _program(functions)))
    differences = {name: _Model(program, name, functions).differences(expected[name]) for name in functions}
    assert {name: text for name, text in differences.items() if text} == {}
    found, said = _run_natively(tmp_path, functions, "--verify=remove", "--optimize")
    assert [name for name in functions if found[name] != expected[name]] == []
    removed = re.search(r"removed (\d+) check\(s\)", said)
    assert removed is not None and int(removed[1]) > COUNT, said
