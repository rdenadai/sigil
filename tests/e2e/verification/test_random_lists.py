"""Random functions with lists and arrays: the model gives what the compiled program gives, or stops where it stops, and
the program without its proven checks does the same, for all their arguments.

Coverage program: docs/examples/04-expert/32a-verified-lists.sl
"""

from __future__ import annotations

import re
from pathlib import Path
from random import Random

from src.verification.program import Program
from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.verification.test_exact_operations import Functions, _Model, _program, _run_natively
from tests.verification.programs import analyze
from tests.verification.solver import needs_z3

pytestmark = [needs_z3, E2E_SKIP]

COUNT = 8


class _Writer:
    """Statements that change a number `c` and the lists `x`, `y` and `z`, of which two can be the same one."""

    def __init__(self, seed: int) -> None:
        self.random = Random(seed)

    def name(self) -> str:
        return self.random.choice("xyz")

    def number(self, depth: int = 1) -> str:
        choose = self.random.choice
        index = choose(["0", "1", "0", f"{self.name()}.len() - 1", "a", "c"])
        plain = choose(["a", "b", "c", "k", f"{self.name()}.get({index})"])
        if depth == 0:
            return plain
        left, right = self.number(depth - 1), self.number(depth - 1)
        return choose([plain, plain, f"({left} {choose('+-')} {right})", f"({left} {choose(['//', '%'])} {right})"])

    def condition(self) -> str:
        left, right = self.number(0), self.number(0)
        first, second = self.name(), self.name()
        return self.random.choice(
            [
                f"{left} < {right}",
                f"{first} == {second}",
                f"{first}.clone() != [a, {left}]",
                f"{left} in {first}",
                f"{first}.len() > {second}.len()",
            ]
        )

    def change(self) -> str:
        value, first = self.number(), self.name()
        return self.random.choice(
            [
                f"c := {value}",
                f"{first}.append({value})",
                f"{first}.append({value})",
                f"{first}.set({self.random.choice(['0', '0', 'c'])}, {value})",
            ]
        )

    def statement(self) -> str:
        value, first, second = self.number(), self.name(), self.name()
        return self.random.choice(
            [
                self.change(),
                f"{first} := {second}",
                f"{first} := {second}.clone()",
                f"{first} := [{value}, ...{second}]",
                f"({first}, c) := ({second}, {value})",
                f"c := ({self.condition()} ? {second}.clone() : [c, a]).get(0)",
                f"c := add({second}.clone(), {value}).get(0)",
            ]
        )

    def function(self) -> tuple[list[str], str, str]:
        lines = [
            "let c = a // 3",
            f"let k: int8 = {self.random.randint(-9, 60)}",
            "let x = [a, b]",
            "let y = [b]",
            "let z = x",
        ]
        for _ in range(3):
            # Two names that hold one list or another after a branch can change none of them.
            lines.append(f"if {self.condition()}:\n        {self.change()}")
            lines.append(self.statement())
        lines.append(f"return {self.number()}")
        return ["int8", "int8"], "int8", "\n    ".join(lines)


def _functions() -> Functions:
    return {f"random_{seed}": _Writer(seed).function() for seed in range(COUNT)}


def test_random_functions_with_lists_do_what_the_model_and_the_proofs_say(tmp_path: Path) -> None:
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


class _LoopWriter(_Writer):
    """The same statements in a loop, with reads that only some facts about the loop make safe."""

    def index(self) -> tuple[str, str]:
        """A condition, and an index of `x`, `y` or `z` that it often makes safe."""
        name = self.name()
        end = self.random.choice([f"{name}.len()", f"{name}.len()", f"{self.name()}.len()"])
        return self.random.choice(
            [
                (f"i < {end}", f"{name}.get(i)"),
                (f"0 <= int64(c) < {end}", f"{name}.get(c)"),
                (f"i > 0 and i <= {end}", f"{name}.get(i - 1)"),
                (f"{end} > 1", f"{name}.get(1)"),
            ]
        )

    def body(self) -> list[str]:
        condition, read = self.index()
        return [
            f"if {condition}:\n            c := {read} // {self.random.choice(['2', '3'])}",
            self.random.choice([self.change(), f"if {self.condition()}:\n            {self.choice_of_way()}"]),
        ]

    def choice_of_way(self) -> str:
        return self.random.choice(["break", "continue", self.change()])

    def function(self) -> tuple[list[str], str, str]:
        lines = ["let c = a // 3", "let k: int8 = 4", "let x = [a, b, a]", "let y = [b, 1 + c]", "let z = x"]
        lines.append(self.change())
        source = self.random.choice(["for i in 0..x.len():", "for i, v in y.clone():", "for i in 0..z.len():"])
        lines.append("\n        ".join([source, *self.body(), *self.body()]))
        condition, read = self.index()
        lines.append(f"let i = x.len() - 1\n    if {condition}:\n        return {read}\n    return c")
        return ["int8", "int8"], "int8", "\n    ".join(lines)


def test_random_loops_over_lists_without_their_proven_checks(tmp_path: Path) -> None:
    functions: Functions = {f"loops_{seed}": _LoopWriter(seed).function() for seed in range(COUNT)}
    expected, _ = _run_natively(tmp_path, functions)
    assert sum(any(value is not None for value in values) for values in expected.values()) > COUNT // 2
    found, said = _run_natively(tmp_path, functions, "--verify=remove", "--optimize")
    assert [name for name in functions if found[name] != expected[name]] == []
    removed = re.search(r"removed (\d+) check\(s\)", said)
    assert removed is not None and int(removed[1]) > COUNT, said
