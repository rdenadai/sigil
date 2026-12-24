"""Values that go into a worker and come back: docs/examples/04-expert/21f-workers.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.workers.programs import run_everywhere

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def round_trip(kind: str, value: str, *, declarations: str = "") -> str:
    """A program that sends a value to a worker, which gives it back; both print it."""
    return f"""{declarations}
fn echo(value: {kind}) -> {kind}:
    print(value)
    return value

async fn main() -> Result[None, WorkerError]:
    let value: {kind} = {value}
    let first = try await worker.join(try worker.spawn(echo, value))
    print(first)
    print(value)
    return Ok(None)
"""


VALUES = {
    "bool": ("true", "true"),
    "byte": ("byte(7)", "7"),
    "char": ("c'x'", "x"),
    "int32": ("-5", "-5"),
    "int64": ("int64(5000000000)", "5000000000"),
    "float32": ("float32(1.5)", "1.5"),
    "float64": ("2.25", "2.25"),
    "complex": ("1 + 2i", "1+2i"),
    "string": ("'text'", "text"),
    "list[int32]": ("[1, 2, 3]", "[1, 2, 3]"),
    "list[string]": ("['a', 'b']", "[a, b]"),
    "list[list[string]]": ("[['a'], ['b', 'c'], []]", "[[a], [b, c], []]"),
    "set[string]": ("{'a', 'b'}", "{a, b}"),
    "map[string, list[int64]]": ("{'a': [int64(1)], 'b': []}", "{a: [1], b: []}"),
    "array[string, 2]": ("!['a', 'b']", "[a, b]"),
    "tuple[string, int32]": ("('a', 1)", "(a, 1)"),
    "tuple[string, ...]": ("('a', 'b')", "(a, b)"),
    "tuple[complex, string]": ("(1i, 'a')", "(0+1i, a)"),
    "Option[string]": ("'a'", "a"),
    "Option[list[string]]": ("None", "None"),
    "Result[list[string], string]": ("Ok(['a'])", "Ok([a])"),
    "Result[int32, string]": ("Err('bad')", "Err(bad)"),
    "Union[int32, string]": ("'a'", "a"),
    "Union[list[int32], tuple[string, string], bool]": ("('a', 'b')", "(a, b)"),
}


@pytest.mark.parametrize("kind", VALUES)
def test_a_value_crosses_and_comes_back(tmp_path: Path, kind: str) -> None:
    value, shown = VALUES[kind]
    run_everywhere(tmp_path, round_trip(kind, value), f"{shown}\n" * 3)


def test_records_cross_with_everything_in_them(tmp_path: Path) -> None:
    source = """record Point:
    x: float64
    y: float64

record Shape[T]:
    name: string
    corners: list[Point]
    tag: Option[T]
    scale: complex

fn rename(shape: Shape[string]) -> Shape[string]:
    return Shape[string] { name: `{shape.name}!`, corners: shape.corners, tag: shape.tag, scale: shape.scale }

fn pick(points: list[Point]) -> Point:
    return points.get(1)

async fn main() -> Result[None, WorkerError]:
    let corners = [Point { x: 0.5, y: 1.5 }]
    let shape = Shape[string] { name: 'line', corners: corners, tag: 'blue', scale: 2i }
    print(try await worker.join(try worker.spawn(rename, shape)))
    print(try await worker.join(try worker.spawn(pick, [Point { x: 0.0, y: 0.0 }, Point { x: 3.0, y: 4.5 }])))
    return Ok(None)
"""
    expected = """Shape { name: line!, corners: [Point { x: 0.5, y: 1.5 }], tag: blue, scale: 0+2i }
Point { x: 3, y: 4.5 }
"""
    run_everywhere(tmp_path, source, expected)


def test_the_worker_gets_a_copy_and_aliases_stay_aliases(tmp_path: Path) -> None:
    source = """fn change(rows: list[list[int32]]) -> list[list[int32]]:
    let first = rows.get(0)
    first.append(9)
    return rows

async fn main() -> Result[None, WorkerError]:
    let row = [1]
    let rows = [row, row]
    let back = try await worker.join(try worker.spawn(change, rows))
    print(rows)
    print(back)
    let first = back.get(0)
    first.append(10)
    print(back)
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "[[1], [1]]\n[[1, 9], [1, 9]]\n[[1, 9, 10], [1, 9, 10]]\n")


def test_every_worker_has_its_own_variables(tmp_path: Path) -> None:
    source = """print('start')

let names: list[string] = ['first']
let count: int32 = 0
const limits: map[string, int32] = {'a': 1}
let (low, high) = (['low'], 1i)

class Shop:
    pub static visits: int32 = 0
    pub static items: list[string] = ['x']

fn visit(name: string) -> list[string]:
    names.append(name)
    count += 1
    Shop.visits += 1
    Shop.items.append(name)
    print(`{names} {count} {limits} {Shop.visits} {Shop.items} {low} {high}`)
    return names

async fn main() -> Result[None, WorkerError]:
    let mine = visit('main')
    print(try await worker.join(try worker.spawn(visit, 'worker')))
    print(mine)
    print(count)
    return Ok(None)
"""
    expected = """start
[first, main] 1 {a: 1} 1 [x, main] [low] 0+1i
start
[first, worker] 1 {a: 1} 1 [x, worker] [low] 0+1i
[first, worker]
[first, main]
1
"""
    run_everywhere(tmp_path, source, expected)


def test_every_worker_has_its_own_static_fields_and_variables_of_other_modules(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        """export let names: list[string] = ['start']
export let count: int32 = 1

export fn bump(name: string) -> int32:
    names.append(name)
    count += 1
    return count
"""
    )
    source = """import state as state
from state import bump

class Shop:
    pub static sold: int32 = 40

fn look(value: None) -> string:
    state.names.append('worker')
    bump('again')
    Shop.sold += 1
    return `{state.names} {state.count} {Shop.sold}`

async fn main() -> Result[None, WorkerError]:
    bump('main')
    Shop.sold += 10
    print(try await worker.join(try worker.spawn(look, None)))
    print(try await worker.join(try worker.spawn(bump, 'direct')))
    print(`{state.names} {state.count} {Shop.sold}`)
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "[start, worker, again] 2 41\n2\n[start, main] 2 50\n")


def test_entries_of_every_form(tmp_path: Path) -> None:
    source = """import std.io as io

fn nothing(value: None) -> None:
    print('nothing')

fn identity[T](value: T) -> T:
    return value

async fn later(name: string) -> string:
    await io.sleep(1)
    return `{name} later`

async fn silent(value: None) -> None:
    await io.sleep(1)
    print('silent')

fn half(value: int64) -> float64:
    return float64(value) / 2.0

fn start[A](value: A) -> Result[Worker[A], WorkerError]:
    return worker.spawn(identity[A], value)

fn join_all(values: list[string]) -> int64:
    return len(values)

fn nested(value: Result[int32, string]) -> Result[int32, string]:
    return value

async fn main() -> Result[None, WorkerError]:
    try await worker.join(try worker.spawn(nothing, None))
    print(try await worker.join(try worker.spawn(identity[list[string]], ['a'])))
    print(try await worker.join(try worker.spawn(later, 'now')))
    try await worker.join(try worker.spawn(silent, None))
    print(try await worker.join(try start(['generic'])))
    print(await worker.join(try worker.spawn(nested, Err('inner'))))
    print(try await worker.join(try worker.spawn(half, 5)))
    print(try await worker.join(try worker.spawn(join_all, [])))
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "nothing\n[a]\nnow later\nsilent\n[generic]\nOk(Err(inner))\n2.5\n0\n")
