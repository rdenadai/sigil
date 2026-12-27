"""Calls that an optimized build evaluates without `comptime`, as in docs/examples/04-expert/33-comptime.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.comptime import calls
from src.comptime.runner import Runner
from src.module_compiler import analyze_module_graph
from tests.comptime.programs import errors, graph_of

FUNCTIONS = """
fn square(x: int64) -> int64:
    return x * x

fn count(turns: int64) -> int64:
    let sum: int64 = 0
    for turn in 0..turns:
        sum += turn
    return sum

fn dashes(turns: int32) -> string:
    let result = ''
    for _ in 0..turns:
        result := `{result}-`
    return result

fn pair() -> tuple[int32, int32]:
    return (1, 2)

fn half[T](x: T) -> T:
    return x

fn loud(x: int64) -> int64:
    print(x)
    return x

fn even(x: int64) -> int64:
    requires x % 2 == 0 and square(x) >= 0
    ensures square(result) == square(x)
    return x

fn add(x: int64, y: int64 = 1) -> int64:
    return x + y

let changed: int64 = 2
const KNOWN: int64 = square(5)
const ASKED: int64 = loud(5)

"""


def evaluated(folder: Path, runner: Runner, body: str) -> list[str]:
    """What an optimized build evaluates in `main`, without the place of each call."""
    graph = graph_of(folder, f"{FUNCTIONS}fn main() -> None:\n    let near: int64 = 3\n    {body}\n")
    lines = analyze_module_graph(graph, runner, optimize=True)[graph.root_name]["evaluated_calls"]
    first = FUNCTIONS.count("\n") + 1
    return [line.split(": ")[1] for line in lines if int(line.split(":")[1]) > first]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("print(square(8))", ["square(...) is 64"]),
        ("print(square(square(2) - 5) - square(3))", ["square(...) is 1", "square(...) is 9"]),
        ("print(square(near) + square(square(2)))", ["square(...) is 16"]),
        ("print(square(square(2) + near))", ["square(...) is 4"]),
        ("print(square(KNOWN))", ["square(...) is 625"]),
        ("print([add(1), add(y=2, x=square(1))])", ["add(...) is 2", "add(...) is 3"]),
        ("print(dashes(3))", ["dashes(...) is '---'"]),
        ("print([even(square(2)), even(square(3))])", ["even(...) is 4"]),
        ("print(half[float64](0.1))", ["half(...) is 0.1"]),
        # A value that is not known, an effect, a result of another kind, a type from the context, or a new argument.
        ("print([square(near), square(changed), square(ASKED)])", []),
        ("print(loud(1))", []),
        ("print(pair())", []),
        ("let wide: float64 = half(0.1)", []),
        ("print([near |> add(), int64(4) |> add(7)])", []),
        # A trap, too many steps, or a long text: the call runs as written.
        ("print([square(9223372036854775807), square(2)])", ["square(...) is 4"]),
        ("print([count(20000000), count(4)])", ["count(...) is 6"]),
        ("print(dashes(5000))", []),
        ("print(comptime square(2))", []),
    ],
)
def test_what_an_optimized_build_evaluates(tmp_path: Path, runner: Runner, body: str, expected: list[str]) -> None:
    assert evaluated(tmp_path, runner, body) == expected


@pytest.mark.parametrize("value", ["![1, 2]", "[1, 2]"])
def test_a_constant_that_the_program_changes_is_not_known(tmp_path: Path, runner: Runner, value: str) -> None:
    source = f"""const TABLE = {value}
fn change() -> None:
    let table = TABLE
    table.set(0, 5)
fn read(offset: int32) -> int32:
    return TABLE.get(0) + offset
fn main() -> None:
    change()
    print(read(1))
"""
    for text, count in ((source, 0), (source.replace("table.set(0, 5)", "print(table)"), 1)):
        graph = graph_of(tmp_path, text)
        assert len(analyze_module_graph(graph, runner, optimize=True)[graph.root_name]["evaluated_calls"]) == count


def test_the_budget_of_a_module_counts_steps(tmp_path: Path, runner: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    # Each turn of count now takes two backward branches. Two calls of count(500) fit, but not a third of count(900).
    monkeypatch.setattr(calls, "MODULE_STEPS", 3500)
    monkeypatch.setattr(calls, "CALL_STEPS", 3000)
    body = "print([count(500), count(4000), count(100)])"
    # The second call ends at the limit of a call or of the module, and leaves nothing for the third.
    assert evaluated(tmp_path, runner, body) == ["count(...) is 124750"]
    assert evaluated(tmp_path, runner, "print([count(500), count(500), count(900)])") == ["count(...) is 124750"] * 2


def test_the_value_is_no_constant(tmp_path: Path, runner: Runner) -> None:
    source = f"{FUNCTIONS}const SIZE = square(2)\nlet x: array[int32, SIZE] = ![1, 2, 3, 4]\nfn main() -> None:\n    print(x)\n"
    assert [error.code for error in errors(tmp_path, runner, source, optimize=True)] == ["E0380"]


def test_a_normal_build_looks_for_nothing(tmp_path: Path, runner: Runner, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> None:
        raise AssertionError("a normal build does not look for calls")

    monkeypatch.setattr(calls.KnownCalls, "__init__", fail)
    source = f"{FUNCTIONS}fn main() -> None:\n    print(square(8))\n"
    assert errors(tmp_path, runner, source) == []
    with pytest.raises(AssertionError, match="does not look"):
        errors(tmp_path, runner, source, optimize=True)
