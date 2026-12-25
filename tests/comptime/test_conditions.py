"""Literals of a refinement type whose condition calls a function, as in docs/examples/04-expert/31-refinement-types.sl."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.comptime import evaluate
from src.comptime.runner import Runner
from src.module_compiler import analyze_module_graph, compile_module_graph
from tests.comptime.programs import NEEDS_POSIX, errors, graph_of

pytestmark = pytest.mark.skipif(NEEDS_POSIX, reason="the evaluation needs a POSIX system")

TYPES = """
import std.numbers.math as math

const LIMIT: int64 = 100
let value = 'a name of the module'

pure fn even(n: int64) -> bool:
    return n % 2 == 0

pure fn some(test: Callable[int64, bool] & {}) -> bool:
    return test(4)

export type Even = int64 where even(value)
export type Small = Even where value < LIMIT
export type Root = float64 where math.sqrt(value) < 3.0
export type Letter = char where even(int64(value))
export type Word = string where value.starts_with('a')
export type Big = int64 where value * value > 5000000000
export type Endless = int64 where forever(value)
export type Bound = int64 where some(lambda value => value == 4)

pure fn forever(n: int64) -> bool:
    let left = n
    loop left != 0:
        left := left + 2
    return true
"""
MAIN = """
fn take(n: Small) -> int64:
    return n

record Box:
    size: Even = 80

fn first[T](item: T) -> Even:
    return 12

fn main() -> None:
    let a: Even = 4
    let b: list[Small] = [2, -6]
    let r: Root = 4
    let l: Letter = c'd'
    let w: Word = 'a\\nb'
    let g: Big = 100000
    let o: Option[Even] = 2 + 2
    let e: Even = o ?? 6
    let box = Box { }
    print(`{a} {b} {r} {l} {w} {g} {o} {e} {take(8)} {box} {first(1)}`)
"""


def checks(tmp_path: Path, runner: Runner, source: str, **modules: str) -> int:
    """How many times the compiled program calls the check of a type."""
    graph = graph_of(tmp_path, source, **modules)
    code = compile_module_graph(graph, analyze_module_graph(graph, runner))
    return sum("call " in line and "contract$check" in line for line in code.splitlines())


def test_a_valid_literal_needs_no_check_in_the_program(tmp_path: Path, runner: Runner) -> None:
    assert checks(tmp_path, runner, TYPES + MAIN) == 0


def test_the_conditions_of_an_imported_type(tmp_path: Path, runner: Runner) -> None:
    names = "Even, Small, Root, Letter, Word, Big"
    main = f"from kinds import {names}\nconst LIMIT = 1\n{MAIN}"
    assert checks(tmp_path, runner, main, kinds=TYPES) == 0
    found = errors(tmp_path, runner, main.replace("take(8)", "take(101)"), kinds=TYPES)
    assert [error.message for error in found] == ["101 is not a valid Small: requires value < LIMIT"]


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("a: Even = 4", "a: Even = 5", "5 is not a valid Even: requires even(value)"),
        ("[2, -6]", "[2, 600]", "600 is not a valid Small: requires value < LIMIT"),
        ("take(8)", "take(9)", "9 is not a valid Small: requires even(value)"),
        ("r: Root = 4", "r: Root = 9.5", "9.5 is not a valid Root: requires math.sqrt(value) < 3.0"),
        ("c'd'", "c'c'", "This value is not a valid Letter: requires even(int64(value))"),
        ("'a\\nb'", "'b'", "'b' is not a valid Word: requires value.starts_with('a')"),
        ("100000", "-10", "-10 is not a valid Big: requires value * value > 5000000000"),
        ("= 80", "= 81", "81 is not a valid Even: requires even(value)"),
        ("?? 6", "?? 7", "7 is not a valid Even: requires even(value)"),
    ],
)
def test_a_literal_that_is_not_valid(tmp_path: Path, runner: Runner, old: str, new: str, message: str) -> None:
    assert old in MAIN
    found = errors(tmp_path, runner, TYPES + MAIN.replace(old, new))
    assert [(error.code, error.message) for error in found] == [("E0401", message)]


def test_a_condition_that_compares_with_a_junction(tmp_path: Path, runner: Runner) -> None:
    source = """
type Step = int32 where value == any(1, 2, 4)

fn main() -> None:
    let steps: list[Step] = [1, 4]
    print(steps)
"""
    assert checks(tmp_path, runner, source) == 0
    found = errors(tmp_path, runner, source.replace("[1, 4]", "[1, 3]"))
    assert [error.message for error in found] == ["3 is not a valid Step: requires value == any(1, 2, 4)"]


def test_a_condition_that_cannot_be_evaluated_stays_in_the_program(tmp_path: Path, runner: Runner) -> None:
    main = "\nfn main() -> None:\n    let a: Endless = 1\n    let b: Even = 222\n    print(a + b)\n"
    assert checks(tmp_path, runner, TYPES + main) == 1


def test_a_condition_with_a_parameter_that_has_the_name_of_the_value(tmp_path: Path, runner: Runner) -> None:
    main = "\nfn main() -> None:\n    let c: Bound = 3\n    print(c)\n"
    assert checks(tmp_path, runner, TYPES + main) == 0
    (error,) = errors(tmp_path, runner, TYPES.replace("value => value == 4", "value => value == 5") + main)
    assert error.message.startswith("3 is not a valid Bound")


def test_a_check_evaluates_only_with_the_library_of_a_build(
    tmp_path: Path, comptime_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(evaluate, "CHECK_SECONDS", 60.0)  # A busy machine would make the value unknown.
    source = TYPES + MAIN.replace("a: Even = 4", "a: Even = 5")
    empty = tmp_path / "empty"
    assert errors(tmp_path, Runner(empty, check=True), source, check=True) == []
    assert not empty.exists()
    found = errors(tmp_path, Runner(comptime_folder, check=True), source, check=True)
    assert [error.code for error in found] == ["E0401"]


def test_only_the_conditions_of_a_check_run_as_quick_code(
    tmp_path: Path, comptime_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quick code needs more stack, so its failure must not be an error that a build does not have."""
    monkeypatch.setattr(evaluate, "CHECK_SECONDS", 60.0)
    asked = []
    run = Runner.run

    def recorded(self: Runner, *arguments: Any, **options: Any) -> Any:
        asked.append(options.get("quick_code", False))
        return run(self, *arguments, **options)

    monkeypatch.setattr(Runner, "run", recorded)
    source = """
pure fn deep(n: int64) -> int64:
    return n == 0 ? 0 : 1 + deep(n + 1)

type Deep = int64 where deep(value) > 0

const KNOWN = comptime deep(0)

fn main() -> None:
    let a: Deep = 1
    print(a + KNOWN)
"""
    assert errors(tmp_path, Runner(comptime_folder, check=True), source, check=True) == []
    assert asked == [False, True]
    asked.clear()
    assert errors(tmp_path, Runner(comptime_folder, check=False), source) == []
    assert asked == [False, False]


@pytest.mark.parametrize(
    ("condition", "good", "bad"),
    [
        ("string where value == 'a' ? true : false", "'a'", "'x'"),
        ("string where value in ['a', ...['b']]", "'b'", "'x'"),
        ("string where value.contains('a')", "'ab'", "'x'"),
        ("string where value.trim().len() == 1", "' a'", "' ab'"),
        ("string where value in NAMES", "'a'", "'x'"),
        ("int32 where value in {1: 'a'}", "1", "2"),
        ("char where value == c'a'", "c'a'", "c'x'"),
        ("char where value in [c'a', c'b']", "c'b'", "c'x'"),
        ("byte where value == b'a'", "b'a'", "b'x'"),
    ],
)
def test_a_condition_alone_that_the_constant_folder_does_not_know(
    tmp_path: Path, runner: Runner, condition: str, good: str, bad: str
) -> None:
    source = f"const NAMES = ['a']\ntype W = {condition}\n\nfn main() -> None:\n    let w: W = "
    assert checks(tmp_path, runner, f"{source}{good}\n    print(w)\n") == 0
    (error,) = errors(tmp_path, runner, f"{source}{bad}\n    print(w)\n")
    assert (error.code, error.line) == ("E0401", 5)
    assert error.message.endswith(f"is not a valid W: requires {condition.partition(' where ')[2]}")
