"""Random functions do the same without their proven checks, for all their arguments.

The seeds are fixed. All the functions are in one program, because most of the time goes to the solver and to LLVM.

Coverage program: docs/examples/04-expert/32-static-verification.sl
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


class _Writer:
    def __init__(self, seed: int) -> None:
        self.random = Random(seed)
        self.names: list[str] = []
        self.is_byte = seed % 4 == 3

    def expression(self, depth: int = 2) -> str:
        choose = self.random.choice
        name = choose(self.names)
        if depth == 0:
            return name
        left, right = self.expression(depth - 1), self.expression(depth - 1)
        return choose(
            [
                name,
                f"({left} {choose('+-*')} {right})",
                f"({left} {choose('+-')} {self.random.randint(1, 60)})",
                f"({left} {choose(['//', '%'])} {choose([right, '7', '3', '(-1)'])})",
                f"({left} {choose(['<<', '>>'])} {choose([right, '1', '3'])})",
                f"({left} {choose(['<', '>=', '=='])} {right} ? {right} : {left})",
                f"abs({left})",
            ]
        )

    def function(self) -> tuple[list[str], str, str]:
        """A function with a value of each kind, and a loop that keeps a value of a refined type."""
        parameter, work, refined = ("byte", "int32", "Limited") if self.is_byte else ("int8", "int8", "Small")
        sources = ("int32(a)", "int32(b)") if self.is_byte else ("a", "b")
        # Bounds from the code: a `requires` would report each of the arguments that it refuses, which is slow.
        bound = self.random.choice(["{}", "{} % 10", "{} // 4"])
        lines = [f"let {name}: {work} = {bound.format(source)}" for name, source in zip("xy", sources, strict=True)]
        self.names = ["x", "y"]
        lines.append(f"let c: {work} = {self.expression()}")
        self.names.append("c")
        if not self.is_byte:
            first, second = self.expression(1), self.expression(1)
            lines += self.random.choice(
                [
                    [
                        f"let d: int8 = match checked({first}, {second}):",
                        "    Ok(n) if n < 100 => n + 1",
                        "    Ok(n) => n - 1",
                        "    Err(_) => c",
                    ],
                    [
                        f"let d: int8 = match shape_of({first}, {second}):",
                        "    Rect { width, height } if height != 0 => width // height",
                        "    Rect { width } => width",
                        "    _ => 2",
                    ],
                    [f"let d: int8 = quotient({first}, {second}) ?? c"],
                ]
            )
            self.names.append("d")
        lines += [
            f"let s: {refined} = 1",
            f"for i in 0..{self.random.randint(1, 4)}:",
            f"    s := {refined}(({self.expression(1)}) % {self.random.randint(1, 50)})",
            f"    c := {self.expression(1)} // {self.random.choice(['(s + 1)', '(s + 60)', '9'])}",
        ]
        self.names.append("s")
        lines.append(f"return {self.expression()}")
        return [parameter, parameter], work, "\n    ".join(lines)


def test_random_functions_without_their_proven_checks(tmp_path: Path) -> None:
    functions: Functions = {f"random_{seed}": _Writer(seed).function() for seed in range(COUNT)}
    expected, _ = _run_natively(tmp_path, functions)
    # The functions give values, and the checks that stay stop some of them.
    assert sum(any(value is not None for value in values) for values in expected.values()) > COUNT // 2
    assert sum(None in values for values in expected.values()) > COUNT // 4
    found, said = _run_natively(tmp_path, functions, "--verify=remove", "--optimize")
    assert [name for name in functions if found[name] != expected[name]] == []
    removed = re.search(r"removed (\d+) check\(s\)", said)
    assert removed is not None and int(removed[1]) > 5 * COUNT, said
