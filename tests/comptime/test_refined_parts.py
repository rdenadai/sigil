"""The parts of a `comptime` value in a type with refinements, as in docs/examples/04-expert/31-refinement-types.sl."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.comptime.runner import Runner
from tests.comptime.programs import NEEDS_POSIX, errors

pytestmark = pytest.mark.skipif(NEEDS_POSIX, reason="the evaluation needs a POSIX system")

DECLARATIONS = """type Port = int32 where 1 <= value <= 65535
type Even = int32 where even(value)
type Tiny = int8 where value > 0
type Ratio = float64 where 0.0 <= value <= 1.0
type Name = string where len(value) > 0
pure fn even(n: int32) -> bool:
    return n % 2 == 0
type Broken = int32 where 10 // (value - 3) >= 0
record Box[T]:
    item: T
    more: list[T]
record Conf:
    ports: list[Port]
    best: Option[Port]
enum Tree[T]:
    Leaf
    Node { value: T, next: Tree[T] }
fn ps() -> list[int32]:
    return [80, 443, 80]
fn opt(n: int32) -> Option[int32]:
    return n > 0 ? n : None
fn tree() -> Tree[int32]:
    return Tree.Node { value: 2, next: Tree.Node { value: 4, next: Tree.Leaf } }
"""
MAIN = "fn main() -> None:\n    print(1)\n"
VALID = """const L: list[Port] = comptime ps()
const S: set[Port] = comptime {80, 443}
const M: map[Name, Port] = comptime {'a': 80}
const M2: map[int64, Port] = comptime {5: 80}
const T: tuple[Port, string] = comptime (80, 'x')
const V: tuple[Port, ...] = comptime (80, 81)
const O: Option[Port] = comptime opt(3)
const N: Option[Port] = comptime opt(0)
const OL: Option[list[Port]] = comptime ps()
const A: array[Port, 2] = comptime ![80, 81]
const I: list[Tiny] = comptime [1, 5, 1]
const R: list[Ratio] = comptime [0.5, 0.25]
const B: Box[Port] = comptime Box { item: 1, more: [2] }
const E: Tree[Port] = comptime tree()
const X: list[Even] = comptime [2, 4, 2]
const XX: list[list[Even]] = comptime [[2], [4, 6]]
const XE: Tree[Even] = comptime tree()
const U: Union[list[Port], string] = comptime ps()
const C: Conf = Conf { ports: comptime ps(), best: comptime opt(2) }
const P = comptime ps()
"""


def test_each_part_enters_the_type_of_the_place(tmp_path: Path, runner: Runner) -> None:
    assert errors(tmp_path, runner, DECLARATIONS + VALID + MAIN) == []
    # A check that has no value accepts it, too.
    assert errors(tmp_path, Runner(tmp_path, check=True), DECLARATIONS + VALID + MAIN, check=True) == []


PORT = "0 is not a valid Port: requires 1 <= value <= 65535"
EVEN = "3 is not a valid Even: requires even(value)"


@pytest.mark.parametrize(
    ("declaration", "code", "message"),
    [
        ("list[Port] = comptime [80, 0]", "E0401", PORT),
        ("set[Port] = comptime {0}", "E0401", PORT),
        ("map[string, Port] = comptime {'a': 0}", "E0401", PORT),
        ("map[Name, int32] = comptime {'': 0}", "E0401", "'' is not a valid Name: requires len(value) > 0"),
        ("tuple[string, Port] = comptime ('a', 0)", "E0401", PORT),
        ("tuple[Port, ...] = comptime (1, 0)", "E0401", PORT),
        ("Option[Port] = comptime opt(70000)", "E0401", PORT.replace("0 is", "70000 is", 1)),
        ("array[Port, 1] = comptime ![0]", "E0401", PORT),
        ("list[Even] = comptime [2, 3]", "E0401", EVEN),
        ("list[list[Even]] = comptime [[2], [2, 3]]", "E0401", EVEN),
        ("Box[Port] = comptime Box { item: 1, more: [0] }", "E0401", PORT),
        ("Tree[Even] = comptime Tree.Node { value: 3, next: Tree.Leaf }", "E0401", EVEN),
        ("Union[list[Port], string] = comptime [0]", "E0401", PORT),
        ("Conf = Conf { ports: comptime [0], best: None }", "E0401", PORT),
        ("list[Tiny] = comptime [300]", "E0380", "Value 300 out of range for int8"),
        ("list[Port] = comptime ['a']", "E0300", "Cannot assign list[string] to list[Port]"),
        ("list[Port] = comptime opt(1)", "E0300", "Cannot assign Option[int32] to list[Port]"),
        ("array[Port, 3] = comptime ![1, 2]", "E0300", "Cannot assign array[int32, 2] to array[Port, 3]"),
    ],
)
def test_a_part_that_cannot_enter(tmp_path: Path, runner: Runner, declaration: str, code: str, message: str) -> None:
    source = f"{DECLARATIONS}const VALUE: {declaration}\n"
    found = errors(tmp_path, runner, source + MAIN)
    assert [(error.code, error.line, error.message) for error in found] == [(code, source.count("\n"), message)]


def test_a_part_whose_condition_fails_is_checked_by_the_program(tmp_path: Path, runner: Runner) -> None:
    from src.module_compiler import analyze_module_graph, compile_module_graph
    from tests.comptime.programs import graph_of

    for value, calls in (("[4, 5]", 0), ("[4, 3]", 1)):
        source = f"{DECLARATIONS}fn go() -> list[Broken]:\n    return comptime {value}\n{MAIN}"
        graph = graph_of(tmp_path, source.replace("print(1)", "print(go())"))
        code = compile_module_graph(graph, analyze_module_graph(graph, runner))
        assert len(re.findall(r"call i32 @[^(]*Broken\$contract\$check", code)) == calls
