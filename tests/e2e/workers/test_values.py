"""Values that go into a worker and come back: docs/examples/04-expert/21f-workers.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.workers.programs import build, run, run_everywhere, run_with_tsan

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
    "Matrix[float64]": ("m![1.5, 2.25]", "[1.5, 2.25]"),
    "Option[Matrix[int8]]": ("None", "None"),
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


def test_a_matrix_is_copied_unless_nothing_else_refers_to_it(tmp_path: Path) -> None:
    """docs/examples/02-intermediate/24-matrices.sl"""
    source = """record Named:
    name: string
    table: Matrix[float64]

fn change(tables: list[Matrix[int32]]) -> list[Matrix[int32]]:
    tables.get(0).set([0, 1], 7)
    print(tables)
    return tables

fn build(size: int64) -> Matrix[bool]:
    return m![true, false]

fn poke(table: Matrix[float64]) -> None:
    table.set([0], 1.0)

fn keep(value: Named) -> Named:
    poke(value.table)
    return value

async fn main() -> Result[None, WorkerError]:
    let table: Matrix[int32] = m![[1, 2], [3, 4]]
    let empty: Matrix[int32] = m![]
    let changed = try await worker.join(try worker.spawn(change, [table, table, empty]))
    table.set([1, 1], 9)
    changed.get(1).set([1, 0], 8)
    print(changed)
    print(table)
    print(try await worker.join(try worker.spawn(build, int64(2))))
    let (tx, rx) = try worker.channel[Union[Matrix[float32], string]](1)
    try await worker.send(tx, m![float32(1.5)])
    print(try await worker.recv(rx))
    print(await worker.join(try worker.spawn(keep, Named { name: 'a', table: m![0.5] })))
    return Ok(None)
"""
    message = "cannot change a frozen matrix"
    shown = "[[[1, 7],\n [3, 4]], [[1, 7],\n [3, 4]], []]"
    again = "[[[1, 7],\n [8, 4]], [[1, 7],\n [8, 4]], []]"
    trapped = f"Err(WorkerError {{ reason: Trapped, message: {message} }})"
    expected = f"{shown}\n{again}\n[[1, 2],\n [3, 9]]\n[true, false]\n[1.5]\n{trapped}\n"
    binary = build(tmp_path, source)
    result = run(binary)
    assert (result.returncode, result.stdout, result.stderr) == (0, expected, f"worker trapped: {message}\n")
    run_with_tsan(tmp_path, expected, stderr=result.stderr)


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


def test_large_record_fields_cross_and_stay_shared(tmp_path: Path) -> None:
    source = """record Leaf:
    names: list[string]
    first: Option[string]
    other: Result[string, string]

record Row:
    a: Leaf
    b: Leaf
    c: Leaf

record Pair:
    left: Row
    right: Option[Row]

fn swap(pairs: list[Pair]) -> list[Pair]:
    let first = pairs.get(0)
    pairs.append(Pair { left: first.right ?? first.left, right: first.left })
    pairs.append(Pair { ...first, right: None })
    return pairs

fn row(name: string) -> Row:
    let leaf = Leaf { names: [name, `{name}2`], first: name, other: Err(`{name}3`) }
    return Row { a: leaf, b: leaf, c: Leaf { ...leaf, first: None } }

async fn main() -> Result[None, WorkerError]:
    let pair = Pair { left: row('x'), right: row('y') }
    let back = try await worker.join(try worker.spawn(swap, [pair, pair]))
    for one in back:
        print(`{one.left.a.names} {one.right?.c?.names?.len() ?? 0}`)
    print(back.get(0) == pair and back.get(1) == pair and back.get(3).left == pair.left)
    return Ok(None)
"""
    run_everywhere(tmp_path, source, "[x, x2] 2\n[x, x2] 2\n[y, y2] 2\n[x, x2] 0\ntrue\n")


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
    source = """import std.files.io as io
import std.chrono.time as time

fn nothing(value: None) -> None:
    print('nothing')

fn identity[T](value: T) -> T:
    return value

async fn later(name: string) -> string:
    await time.sleep(time.milliseconds(1))
    return `{name} later`

async fn silent(value: None) -> None:
    await time.sleep(time.milliseconds(1))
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


def test_enums_cross_at_any_depth(tmp_path: Path) -> None:
    """docs/examples/03-advanced/15g-enums.sl"""
    source = """from std.concurrent.worker import Receiver, Sender

enum Tree[T]:
    Leaf
    Node { value: T, left: Tree[T], right: Tree[T] }

enum Color:
    Red
    Green

enum Command:
    Draw { color: Color, tree: Tree[string] }
    Reply { out: Sender[Command], names: list[string] }
    Stop

enum Chain:
    End
    Link { name: string, next: Chain }

async fn show(text: string) -> bool:
    print(text)
    return true

async fn answer(out: Sender[Command], name: string) -> bool:
    let tree = Tree.Node { value: name, left: Tree.Leaf, right: Tree.Leaf }
    let _ = await worker.send(out, Command.Draw { color: Color.Green, tree: tree })
    return true

async fn serve(commands: Receiver[Command]) -> Result[None, WorkerError]:
    let more = true
    loop more:
        let next = try await worker.recv(commands)
        more := match next ?? Command.Stop:
            Command.Draw { color, tree } => await show(`{color} {tree}`)
            Command.Reply { out, names } => await answer(out, names.get(0))
            Command.Stop => false
    return Ok(None)

fn build(count: int32) -> Chain:
    let chain = Chain.End
    for i in 0..count:
        chain := Chain.Link { name: `{i}`, next: chain }
    return chain

fn after(chain: Chain) -> Option[Chain]:
    return match chain:
        Chain.Link { next } => next
        Chain.End => None

fn length(chain: Chain) -> int32:
    let count = 0
    let rest = chain
    loop true:
        let next = after(rest)
        if next is None:
            break
        rest := next ?? Chain.End
        count += 1
    return count

fn describe(command: Command) -> string:
    return match command:
        Command.Draw { color, tree } => `{color} {tree}`
        _ => 'other'

fn paint(color: Color) -> Color:
    print(color)
    return Color.Red

async fn main() -> Result[None, WorkerError]:
    print(try await worker.join(try worker.spawn(paint, Color.Green)))
    let (tx, commands) = try worker.channel[Command](2)
    let (back, answers) = try worker.channel[Command](2)
    let server = try worker.spawn(serve, commands)
    let leaf = Tree.Node { value: 'shared', left: Tree.Leaf, right: Tree.Leaf }
    try await worker.send(tx, Command.Draw { color: Color.Red, tree: Tree.Node { value: 'top', left: leaf, right: leaf } })
    try await worker.send(tx, Command.Reply { out: back, names: ['a', 'b'] })
    let got = try await worker.recv(answers)
    print(describe(got ?? Command.Stop))
    worker.close(tx)
    print(await worker.join(server))
    print(leaf)
    let long = try await worker.join(try worker.spawn(build, 300000))
    print(length(long))
    print(try await worker.join(try worker.spawn(length, long)))
    print(length(long))
    return Ok(None)
"""
    node = "Node {{ value: {}, left: {}, right: {} }}"
    shared = node.format("shared", "Leaf", "Leaf")
    expected = f"""Green
Red
Red {node.format("top", shared, shared)}
Green {node.format("a", "Leaf", "Leaf")}
Ok(None)
{shared}
300000
300000
300000
"""
    run_everywhere(tmp_path, source, expected)


def test_refined_values_cross_as_their_base_type(tmp_path: Path) -> None:
    declarations = "type Port = int32 where value > 0\nrecord Site:\n    port: Port\n    others: list[Port]"
    program = round_trip("Site", "Site { port: 80, others: [22, 443] }", declarations=declarations)
    text = "Site { port: 80, others: [22, 443] }\n"
    run_everywhere(tmp_path, program, text * 3)
