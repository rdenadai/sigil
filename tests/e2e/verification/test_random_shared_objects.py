"""Random functions whose lists and objects change behind another name do the same without their proven checks.

Each one calls pure functions that make and read lists, and others that change them, also a list in a list and an
object in an `Option`. Some of the branches never run.

Coverage program: docs/examples/04-expert/32a-verified-lists.sl
"""

from __future__ import annotations

import re
from pathlib import Path
from random import Random

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.verification.test_exact_operations import Functions, _run_natively
from tests.verification.solver import needs_z3

pytestmark = [needs_z3, E2E_SKIP]

COUNT = 12
SOURCE = """class Box:
    pub size: int32 = 1

fn grow(b: Option[Box], by: int32) -> None:
    requires by > 0
    match b:
        x: Box => x.size += by
        _ => print(0)

pure fn peek(b: Option[Box]) -> int32:
    ensures 0 <= result < 1000000
    return match b:
        x: Box => x.size
        _ => 0

fn add(xs: list[int32]) -> None:
    requires xs.len() >= 0
    xs.append(3)

fn cut(xs: list[int32]) -> None:
    ensures xs.len() >= 0
    if xs.len() > 0:
        let _ = xs.remove(0)

fn swap(m: list[list[int32]]) -> None:
    requires m.len() > 1
    m.set(0, m.get(1))

pure fn mk(n: int32) -> list[int32]:
    ensures result.len() == 2 and result.get(0) == n
    return [n, 1]

pure fn maybe(n: int32) -> Option[list[int32]]:
    ensures result is not None or n < 0
    return n < 0 ? None : [n, n]

pure fn kept(xs: list[int32]) -> list[int32]:
    ensures result == xs
    return xs

pure fn size(xs: list[int32]) -> int64:
    ensures 0 <= result < 1000000
    return xs.len()

pure fn inner(m: list[list[int32]]) -> int64:
    ensures 0 <= result < 1000000
    return m.len() == 0 ? 0 : m.get(0).len()

"""


class _Writer:
    """Statements over the lists `x`, `y` and `z`, the list `m` of lists, and the object `o`."""

    def __init__(self, seed: int) -> None:
        self.random = Random(seed)

    def list(self) -> str:
        return self.random.choice("xyz")

    def made(self) -> str:
        number = self.random.choice(["n", "3", "3", "k"])
        return self.random.choice(
            [
                f"mk({number})",
                f"mk({number})",
                f"maybe({number}) ?? [k]",
                f"kept({self.list()})",
                f"[...{self.list()}, n]",
            ]
        )

    def size(self) -> str:
        return self.random.choice(
            [
                f"size({self.list()})",
                "size(m.get(0))",
                "size(m.get(1))",
                "inner(m)",
                f"{self.list()}.len()",
                "int64(peek(o))",
                f"size({self.made()})",
            ]
        )

    def change(self) -> str:
        choose = self.random.choice
        return choose(
            [
                f"{choose(['add', 'cut'])}({self.list()})",
                f"{choose(['add', 'cut'])}({self.list()})",
                f"{choose(['add', 'cut'])}(x)",
                "swap(m)",
                "grow(o, 2)",
                f"p := {self.size()}",
            ]
        )

    def read(self) -> str:
        name, other = self.list(), self.list()
        return self.random.choice(
            [
                f"c := c // int32({self.random.choice([1, 7])} + {self.size()} - p)",
                f"p := {self.size()}",
                f"p := {self.size()}",
                f"if {self.size()} > 1:\n        c := {name}.get(1)",
                f"if {name}.len() > 1:\n        c := {name}.get(1)",
                f"if {self.size()} == {self.size()}:\n        c := {name}.get(0)",
                f"if {name} == {other}:\n        c := {name}.len() > 0 ? {other}.get(0) : 5",
                f"c := mk(3).get(0) + {name}.get(1)",
            ]
        )

    def never(self) -> str:
        """A branch that the numbers rule out, with a list that no process could hold."""
        name = self.list()
        lines = [f"let q0 = {name}"]
        lines += [
            f"let q{step + 1} = [{', '.join([f'...q{step}'] * 8)}]" for step in range(self.random.choice([2, 16]))
        ]
        return "\n        ".join(["if n > 5 and k < 5 and n < k:", *lines, "c := int32(q2.len() % 7)"])

    def body(self) -> str:
        lines = ["let n = int32(a)", "let k = int32(b)", "let c = n", "let p: int64 = 1"]
        lines += [
            f"let x = {self.random.choice(['mk(3)', 'mk(n)', '[n, k]'])}",
            "let y = mk(3)",
        ]
        lines += [f"let z = {self.random.choice(['x', 'mk(3)', 'kept(y)'])}", f"let m = [{self.list()}, {self.list()}]"]
        for _ in range(4):
            lines.append(self.read())
            lines.append(self.change())
            if self.random.random() < 0.3:
                lines.append(f"if n > k:\n        {self.change()}\n    else:\n        {self.change()}")
        if self.random.random() < 0.3:
            lines.append(self.never())
        lines += [self.read(), self.read(), "return c"]
        return "\n    ".join(lines)


def _programs(seeds: range) -> tuple[Functions, str]:
    """The functions with an object of their own, which is all that verification does not follow, and the others."""
    functions: Functions = {}
    others = SOURCE
    for seed in seeds:
        others += f"fn work_{seed}(a: int8, b: int8, o: Option[Box]) -> int32:\n    {_Writer(seed).body()}\n\n"
        functions[f"shared_{seed}"] = ["int8", "int8"], "int32", f"return work_{seed}(a, b, Box())"
    return functions, others


def test_random_functions_that_share_objects_without_their_proven_checks(tmp_path: Path) -> None:
    with_result, with_stop, removed = 0, 0, 0
    for first in range(0, COUNT, 4):  # The proofs of all of them in one program take long.
        functions, others = _programs(range(first, first + 4))
        expected, _ = _run_natively(tmp_path, functions, others=others, word="fn")
        stops = (tmp_path / "stops.txt").read_text()
        found, said = _run_natively(tmp_path, functions, "--verify=remove", "--optimize", others=others, word="fn")
        assert [name for name in functions if found[name] != expected[name]] == []
        assert (tmp_path / "stops.txt").read_text() == stops
        with_result += sum(any(value is not None for value in values) for values in expected.values())
        with_stop += sum(None in values for values in expected.values())
        summary = re.search(r"removed (\d+) check\(s\)", said)
        assert summary is not None, said
        removed += int(summary[1])
    assert with_result > COUNT // 2
    assert with_stop > COUNT // 4
    assert removed > 3 * COUNT
