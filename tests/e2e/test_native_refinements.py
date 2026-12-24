"""Refinement types at run time: the check runs once, and after it a value is one of the base type."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


# Coverage: docs/examples/04-expert/31-refinement-types.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]

PORT = "type Port = int32 where 1 <= value <= 65535\n"


@pytest.mark.parametrize("optimize", [False, True])
@pytest.mark.parametrize("call", ["Port(n - 80)", "n - 80 |> Port"])
def test_a_value_that_is_not_valid_stops_the_program(tmp_path: Path, optimize: bool, call: str) -> None:
    source = f"{PORT}fn open(n: int32) -> Port:\n    return {call}\n\nfn main() -> None:\n    print(open(81))\n    print(open(80))\n"
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert (result.returncode, result.stdout) == (-6, "1\n")
    report = result.stderr.splitlines()
    assert report[:2] == ["contract violated: Port requires 1 <= value <= 65535", "  --> program.sl:1:19"]
    assert report[2].startswith("  value: program.sl:3:")
    assert report[3:] == ["  blame: conversion"]


def test_a_failed_condition_of_the_base_names_the_type(tmp_path: Path) -> None:
    source = (
        f"{PORT}type Small = Port where value < 1024\nfn main() -> None:\n    let n = int32('0')\n    print(Small(n))\n"
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == -6
    assert result.stderr.startswith("contract violated: Port requires 1 <= value <= 65535\n  --> program.sl:1:19\n")


def test_a_literal_whose_condition_the_compiler_does_not_evaluate_is_checked_at_run_time(tmp_path: Path) -> None:
    # The condition stops for 5, so it has no answer before the program runs.
    source = """\
pure fn holds(n: int32) -> bool:
    return 100 // (5 - n) > 0

type Low = int32 where holds(value)

fn main() -> None:
    let a: Low = 4
    print(a)
    let b: list[Low] = [2, 5]
    print(b)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode < 0, result.stdout) == (True, "4\n")
    assert "division by zero" in result.stderr and "inside contract: Low requires holds(value)" in result.stderr


VALUES = """\
type Port = int32 where 1 <= value <= 65535
type Small = Port where value < 1024
type Name = string where 0 < len(value) <= 8
type Rate = float64 where 0.0 < value
type Card = Item where value.price > 0
type Pair = tuple[int32, string] where ordered(value)

record Item:
    price: int32
    names: tuple[string, string]

record Box[T]:
    v: T

class Track[T]:
    v: T

    pub fn new(v: T):
        self.v = v

    pub fn get(self) -> T:
        return self.v

protocol Holder:
    type Value
    fn get(self) -> Value:
        ...

literal p: Port = Port($value)

pure fn ordered(pair: tuple[int32, string]) -> bool:
    let (n, text) = pair
    return n < 9 and len(text) > 0

fn build(i: int32) -> Name:
    return Name(`n{i}`)

fn push[T](xs: list[T], x: T) -> None:
    xs.append(x)

fn size[T: Sized](x: T) -> int64:
    return len(x)

fn hold(h: Holder[Value = Name]) -> Name:
    return h.get()

fn pick(n: int32, port: Port) -> Option[Union[Port, Name]]:
    return match n:
        1 => None
        2 => port
        3 => 7
        _ => 'lit'

"""

GROUPS = {
    "operations": (
        """\
let s: Small = 5
    let port: Port = s
    print(port + s * 2)
    print(-port)
    print(port == 5 and port < 6 and port != s + 1)
    print(float64(port) / 2.0)
    print(5p)
    let rate: Rate = 0.5
    print(rate ** 2.0)
    let name = build(4)
    print(`{name} {size(name)} {name == 'n4'}`)
    print(name.len())
""",
        "15\n-5\ntrue\n2.5\n5\n0.25\nn4 2 true\n2\n",
    ),
    "conversions": (
        """\
print(Port.from(int32('8080')))
    print(Port.from(int32('0')))
    print(Card.from(Item { price: 0, names: (`x{2}`, 'y') }))
    let item: Item = Card(Item { price: 4, names: (`x{2}`, 'y') })
    print(item)
    print(Pair((1, `a{1}`)))
    print(match Name.from(`long {item}`):
        Ok(name) => name
        Err(error) => error.message
    )
""",
        "Ok(8080)\n"
        "Err(RefinementError { type_name: Port, message: requires 1 <= value <= 65535 })\n"
        "Err(RefinementError { type_name: Card, message: requires value.price > 0 })\n"
        "Item { price: 4, names: (x2, y) }\n(1, a1)\nrequires 0 < len(value) <= 8\n",
    ),
    "collections": (
        """\
let ports: list[Port] = [3, 1]
    push(ports, 2)
    push(ports, ports.get(0))
    ports.sort()
    print(ports)
    print(ports == [1, 2, 3, 3] and 3 in ports)
    let total = 0
    for port in ports:
        total += port
    print(total)
    let table: map[Name, list[Port]] = {'web': [80, 443]}
    table.set(build(1), ports)
    print(table)
    let names: set[Name] = {'a', 'b', 'a'}
    names.add(build(2))
    print(names.contains('n2') and 'a' in names)
    print([...ports, 0])
    print(ports |> filter(lambda x: Port -> bool => x > 2) |> to_list)
""",
        "[1, 2, 3, 3]\ntrue\n9\n{web: [80, 443], n1: [1, 2, 3, 3]}\ntrue\n[1, 2, 3, 3, 0]\nOk([3, 3])\n",
    ),
    "unions and options": (
        """\
for n in 1..5:
        print(pick(n, 9))
    let u: Union[Port, Name] = build(3)
    print(match u:
        port: Port => `port {port + 1}`
        name: Name => `name {name}`
    )
    print(u is Name ? 'name' : 'port')
    let o: Option[Port] = None
    print(o ?? 0)
    let q: Port = o ?? (total() > 1 ? 3 : 4)
    print(q)
""",
        "None\n9\n7\nlit\nname n3\nname\n0\n3\n",
    ),
    "classes and generics": (
        """\
let track = Track[Name](build(5))
    print(hold(track))
    print(track.get() == 'n5')
    let box: Box[Port] = Box { v: 5 }
    let wide: Box[int32] = box
    print(wide)
    let next = lambda x: Port -> Port => Port(x + 1)
    print(next(next(5)))
""",
        "n5\ntrue\nBox { v: 5 }\n7\n",
    ),
}


@pytest.mark.parametrize("group", GROUPS)
def test_a_checked_value_acts_as_its_base(tmp_path: Path, group: str) -> None:
    body, expected = GROUPS[group]
    source = f"{VALUES}fn total() -> int32:\n    return 2\n\nfn main() -> None:\n    {body}"
    run_with_asan(tmp_path, source, expected)


def test_a_function_that_nothing_calls_can_take_a_type_with_a_refinement_inside(tmp_path: Path) -> None:
    source = f"""\
{PORT}
fn unused(port: Option[Port]) -> bool:
    return (port ?? 80) > 10

fn main() -> None:
    print('ok')
"""
    run_with_asan(tmp_path, source, "ok\n")


def test_effects_tasks_and_generators_carry_a_refinement(tmp_path: Path) -> None:
    source = f"""\
{PORT}
effect Ask:
    fn port() -> Port:
        ...

fn asks() -> int32 & {{Ask}}:
    let port: Port = perform Ask.port()
    return port + 1

fn ports() -> Iterator[Port]:
    yield 1
    yield Port(int32('22'))

async fn later(port: Port) -> Port:
    return port

async fn main() -> None:
    print(handle asks():
        effect Ask.port() => resume 80
    )
    print(ports() |> transform(lambda x: Port -> Port => x) |> to_list)
    let got: Port = await later(443)
    print(got)
"""
    run_with_asan(tmp_path, source, "81\nOk([1, 22])\n443\n")


def test_another_module_uses_the_check_of_the_type(tmp_path: Path) -> None:
    (tmp_path / "net.sl").write_text("""\
module net

const LIMIT = 65535

export type Port = int32 where valid(value)
export type Low = Port where value < 1024

pure fn valid(n: int32) -> bool:
    return 1 <= n <= LIMIT

export record Server:
    host: string
    port: Port = 80

export class Pool:
    pub items: list[Port] = []

    pub fn add(self, port: Port) -> int64:
        self.items.append(port)
        return len(self.items)
""")
    source = """\
import net
from net import Low as Small, Server

fn parse(text: string) -> Result[net.Port, string]:
    return match net.Port.from(int32(text)):
        Ok(port) => Ok(port)
        Err(error) => Err(`{error.type_name}: {error.message}`)

fn main() -> None:
    let port = net.Port(443)
    print(Server { host: 'a', port: port })
    print(Server { host: 'a' })
    let pool = net.Pool()
    pool.add(5)
    print(pool.add(port))
    print(pool.items)
    print(parse('77'))
    print(parse('0'))
    print(Small.from(port))
    print(Small(int32('70000')))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == -6
    assert result.stdout == (
        "Server { host: a, port: 443 }\nServer { host: a, port: 80 }\n2\n[5, 443]\nOk(77)\n"
        "Err(Port: requires valid(value))\nOk(443)\n"
    )
    assert result.stderr.startswith("contract violated: Port requires valid(value)\n  --> net.sl:5:26\n")


SMALL = """type Small = int32 where 0 <= value <= 100
record Held[T]:
    v: T
record Row:
    v: list[Option[int32]]
class Box:
    pub v: list[Option[int32]]
    fn new(self, v: list[Option[int32]]) -> None:
        self.v = v
effect Step:
    fn next() -> None:
        ...
fn some() -> Option[Small]:
    return Small(5)
fn done() -> Result[Small, string]:
    return Ok(Small(5))
fn pair() -> tuple[Small, string]:
    return (Small(5), 'a')
fn held() -> Held[Small]:
    return Held { v: Small(5) }
fn either() -> Union[Small, string]:
    return Small(5)
"""


def test_a_value_with_a_refinement_inside_enters_a_new_collection(tmp_path: Path) -> None:
    source = f"""{SMALL}fn returned() -> list[Option[int32]]:
    return [some()]
fn passed(v: list[Option[int32]]) -> list[Option[int32]]:
    return v
fn named(first: int32, v: map[string, Option[int32]]) -> map[string, Option[int32]]:
    return v
fn twice[T](v: Option[T]) -> list[Option[T]]:
    let a: list[Option[T]] = [v]
    return [...a, v]
fn asked() -> list[Option[int32]] & {{Step}}:
    let a: list[Option[int32]] = [some(), 700]
    perform Step.next()
    return [some(), ...a]
fn main() -> None:
    let a: list[Option[int32]] = [some(), None, 700]
    a.append(900)
    print(a)
    let b: list[Result[int32, string]] = [done(), Err('q'), Ok(700)]
    print(b)
    let c: list[tuple[int32, string]] = [pair(), (700, 'b')]
    print(c)
    let d: list[Held[int32]] = [held(), Held {{ v: 700 }}]
    for item in d:
        print(item.v)
    let e: list[Union[int32, string]] = [either(), 'z', 700]
    print(len(e))
    let s: set[Option[int32]] = {{some()}}
    print(s)
    let m: map[string, Option[int32]] = {{'a': some()}}
    print(m)
    let k: map[tuple[int32, string], int32] = {{pair(): 1}}
    print(k)
    let ar: array[Option[int32], 1] = ![some()]
    print(ar)
    let n: list[list[Option[int32]]] = [[some()], []]
    print(n)
    let w: list[Option[int64]] = [some()]
    print(w)
    print(returned())
    print(passed([some(), 700]))
    print(named(v={{'a': some()}}, first=1))
    print(Row {{ v: [some()] }}.v)
    print(Box([some(), 3]).v)
    let r: Result[list[Option[int32]], string] = Ok([some()])
    print(r)
    print(twice(some()))
    print(handle asked():
        effect Step.next():
            let once = resume None
            return resume None
    )
"""
    expected = """[5, None, 700, 900]
[Ok(5), Err(q), Ok(700)]
[(5, a), (700, b)]
5
700
3
{5}
{a: 5}
{(5, a): 1}
[5]
[[5], []]
[5]
[5]
[5, 700]
{a: 5}
[5]
[5, 3]
Ok([5])
[5, 5]
[5, 5, 700]
"""
    run_with_asan(tmp_path, source, expected)


def test_a_collection_that_has_a_name_keeps_its_refined_elements(tmp_path: Path) -> None:
    head = f"{SMALL}fn main() -> None:\n    let a = [some()]\n"
    for body in ("let b: list[Option[int32]] = a", "let b: list[list[Option[int32]]] = [a]"):
        assert "error[E0300]: Cannot assign list[" in run_program(tmp_path, f"{head}    {body}\n").stderr
