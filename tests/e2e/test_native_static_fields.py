"""Static fields share the storage and the initialization order of module variables."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_static_fields_are_shared_and_release_their_values(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/11-classes.sl
    run_with_asan(
        tmp_path,
        """class Leaf:
    pub n: int32 = 1
    pub name: string = 'leaf'

fn early() -> int32:
    return Shop.count

let first = early()

class Shop:
    pub static count: int32 = 5
    pub static name: string = 'shop'
    pub static items: list[string] = ['x']
    pub static maybe: Option[string]
    pub static leaf: Leaf = Leaf()
    pub static made: string = `made {first}`
    pub static turn: complex = 1i
    pub static last: Option[Shop]
    pub x: int32 = 1

    fn new():
        Shop.count += 1

    static fn twice() -> int32:
        return Shop.count * 2

    fn tag(self) -> string:
        Shop.name := `{Shop.name}!`
        return Shop.name

class Branch(Shop):
    pub y: int32 = 2

fn main() -> None:
    let shop = Shop()
    print(`{first} {Shop.count}`)
    Branch.count := 20
    Shop.count++
    print(Shop.twice())
    print(shop.tag())
    Shop.items.append(`y {1}`)
    print(Shop.items)
    Shop.items := [`z {1}`]
    print(Shop.items)
    Shop.maybe := `maybe {1}`
    print(Shop.maybe ?? 'empty')
    Shop.leaf.n := 4
    Shop.leaf.n++
    Shop.leaf.name := `named {1}`
    print(`{Shop.leaf.n} {Shop.leaf.name} {Shop.made}`)
    Shop.leaf := Leaf()
    print(Shop.leaf.n)
    Shop.turn += 2
    print(Shop.turn)
    Shop.last := shop
    print(Shop.last is None)
    let add = lambda value: int32 -> int32 => value + Shop.count
    print(add(1))
""",
        "5 6\n42\nshop!\n[x, y 1]\n[z 1]\nmaybe 1\n5 named 1 made 5\n1\n2+1i\nfalse\n22\n",
    )


def test_static_fields_in_effectful_async_and_generic_code(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> int32:
        ...

class State:
    pub static total: int32 = 0
    pub static name: string = `name {1}`

fn work() -> int32 & {Ask}:
    State.total += 1
    let first = perform Ask.ask()
    State.total += first
    State.name := `asked {first}`
    let second = perform Ask.ask()
    State.total++
    return State.total + second

fn count[T](value: T) -> T:
    State.total += 100
    return value

async fn later() -> string:
    State.name := `later {State.total}`
    return State.name

async fn main() -> None:
    let result = handle work():
        effect Ask.ask() => resume 3
    print(`{result} {State.name}`)
    print(count('text'))
    print(await later())
""",
        "8 asked 3\ntext\nlater 105\n",
    )


def test_static_fields_through_a_module(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/12-modules.sl
    (tmp_path / "state.sl").write_text(
        """export class Leaf:
    pub n: int32 = 1

export class Counter:
    pub static total: int32 = 5
    pub static leaf: Leaf = Leaf()
    static hidden: int32 = 1
    pub static const limit: int32 = 9

    pub static fn bump() -> int32:
        Counter.hidden += 1
        return Counter.total + Counter.hidden

export fn current(value: int32 = Counter.total) -> int32:
    return value
"""
    )
    result = run_program(
        tmp_path,
        """import state
from state import Counter, current

class Child(Counter):
    pub own: int32 = 1

fn main() -> None:
    state.Counter.total := 10
    state.Counter.total += 1
    state.Counter.total++
    state.Counter.leaf.n := 7
    state.Counter.leaf.n++
    print(`{Counter.total} {Child.total} {current()} {state.Counter.bump()}`)
    print(`{Counter.leaf.n} {state.Counter.leaf.n} {state.Counter.limit}`)
""",
        capture_native_output=True,
    )
    assert (result.stdout, result.stderr) == ("12 12 12 14\n8 8 9\n", "")
    private = run_program(tmp_path, "import state\n\nfn main() -> None:\n    print(state.Counter.hidden)\n")
    assert "error[E0368]: Cannot access private attribute 'hidden'" in private.stderr
