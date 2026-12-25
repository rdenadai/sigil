"""The arguments of `super(...)` have their values before a parent runs, from left to right.

Each program runs without effects, and again where the function that makes the values performs one.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary


# Coverage: docs/examples/02-intermediate/15-constructors-and-c3.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]

# `made` prints its text and returns a new one. A `&` stands where the version with effects declares them.
MADE = """
fn made(text: string) -> string&:
    print(text)
    if text == 'stop':
        assert(text == 'go')
    return `<{text}>`
"""
EFFECT = """
effect Make:
    fn make(text: string) -> string:
        ...

fn made(text: string) -> string&:
    return perform Make.make(text)

fn told(text: string) -> string:
    print(text)
    if text == 'stop':
        assert(text == 'go')
    return `<{text}>`
"""
ROOT = """
class R:
    pub r: string
    pub d: string
    fn new(r: string, d: string = made('default')) -> None&:
        self.r = r
        self.d = d
        print(`R {r} {d}`)
"""
SIDES = """
class M(R):
    pub m: string
    fn new(m: string) -> None&:
        super(d=made('M.d'), r=made('M.r'))
        self.m = m
        print(`M {m}`)

class O(R):
    pub o: string
    fn new(o: string) -> None&:
        super(made('O.r'))
        self.o = o
        print(`O {o}`)
"""
MAIN = """
fn build() -> None&:
    let b = B()
    print(`{b.r} {b.d}`)

fn main() -> None:
    RUN
"""
PROGRAMS = {
    "one-parent": (
        ROOT + "\nclass B(R):\n    fn new() -> None&:\n        super(d=made('d'), r=made('r'))\n",
        "d r | R <r> <d> | <r> <d>",
    ),
    "default": (
        ROOT + "\nclass B(R):\n    fn new() -> None&:\n        super(made('r'))\n",
        "r default | R <r> <default> | <r> <default>",
    ),
    # `O` is the last to give `r`, and leaves `d` to its default.
    "diamond": (
        ROOT
        + SIDES
        + "\nclass B(M, O):\n    fn new() -> None&:\n        super(o=made('o'), r=made('r'), m=made('m'))\n",
        "o r m M.d M.r O.r default | R <O.r> <default> | O <o> | M <m> | <O.r> <default>",
    ),
    "two-parents": (
        ROOT
        + "\nclass O:\n    fn new(o: string) -> None&:\n        print(`O {o}`)\n"
        + "\nclass B(R, O):\n    fn new() -> None&:\n        super(o=made('o'), d=made('d'), r=made('r'))\n",
        "o d r | R <r> <d> | O <o> | <r> <d>",
    ),
}


def without(source: str) -> str:
    return (MADE + source + MAIN.replace("RUN", "build()")).replace("&", "")


def with_effects(source: str, clause: str = "resume told(text)") -> str:
    run = f"handle build():\n        effect Make.make(text) => {clause}"
    return (EFFECT + source + MAIN.replace("RUN", run)).replace("&", " & {Make}")


@pytest.mark.parametrize("version", [without, with_effects])
@pytest.mark.parametrize("name", PROGRAMS)
def test_arguments_come_before_the_parents(tmp_path: Path, name: str, version) -> None:
    source, steps = PROGRAMS[name]
    # The steps before the first `|` print one word each.
    made, *lines = steps.split(" | ")
    _, checked = binaries(tmp_path, version(source))
    assert run_asan_binary(checked).stdout == "\n".join([*made.split(), *lines, ""])


@pytest.mark.parametrize("version", [without, with_effects])
def test_a_trap_after_the_first_argument_runs_no_parent(tmp_path: Path, version) -> None:
    source = PROGRAMS["two-parents"][0].replace("made('d')", "made('stop')")
    _, checked = binaries(tmp_path, version(source))
    result = run_asan_binary(checked)
    assert result.returncode != 0
    assert result.stdout == "o\nstop\n"
    assert "assertion failed" in result.stderr


def test_a_handler_that_leaves_drops_the_first_argument(tmp_path: Path) -> None:
    # The first argument is a new text that no parent has yet.
    source = re.sub(r"made\('o'\)", "`own{1}`", PROGRAMS["two-parents"][0])
    _, checked = binaries(tmp_path, with_effects(source, "abort None"))
    assert run_asan_binary(checked).stdout == ""


def test_an_argument_keeps_its_value_when_a_parent_changes_the_variable(tmp_path: Path) -> None:
    _, checked = binaries(
        tmp_path,
        """let shared: string = `one{1}`

class M:
    fn new(m: string):
        shared := `two{m}`

class O:
    pub o: string
    fn new(o: string):
        self.o = o

class B(M, O):
    fn new():
        super(o=shared, m=shared)

fn main() -> None:
    print(`{B().o} {shared}`)
""",
    )
    assert run_asan_binary(checked).stdout == "one1 twoone1\n"


def test_the_arguments_of_a_spread_and_of_generic_parents(tmp_path: Path) -> None:
    _, checked = binaries(
        tmp_path,
        """class A[T]:
    pub values: list[T]
    pub name: Option[string]
    fn new(values: list[T], name: Option[string]):
        print('A')
        self.values = values
        self.name = name

class B(A[int64]):
    fn new(text: string):
        super([1, text.len()], `b{text}`)

class C(A[string]):
    fn new(text: string):
        super(...([text, `c{text}`], text))

class D(C):
    fn new():
        super(`d{1}`)

fn main() -> None:
    let b = B('xyz')
    let d = D()
    print(`{b.values} {b.name ?? '-'} {d.values} {d.name ?? '-'}`)
""",
    )
    assert run_asan_binary(checked).stdout == "A\nA\n[1, 3] bxyz [d1, cd1] d1\n"
