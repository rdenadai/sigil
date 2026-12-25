"""Type aliases in every place that takes a type. Coverage: docs/examples/03-advanced/15i-type-aliases.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

SHAPES = """\
from std.data.collections import SortedMap

export record Point:
    x: int32

record Hidden[T]:
    x: T

let SIZE = 2

export type Item = Union[Point, Table, int32]
export type Spot = Point
export type Table = SortedMap[string, int32]
export type Secret = Hidden[int32]
export type Pair = array[int32, SIZE]
export type Key = Comparable
export type Port = int32 where value > 0
export type Gate = Port

export fn show(item: Item) -> string:
    return match item:
        _: Spot => 'spot'
        t: Table => `table of {len(t)}`
        n: int32 => `int {n}`

export fn top[T: Key](a: T, b: T) -> T:
    return a < b ? b : a
"""


def test_aliases_of_another_module(tmp_path: Path) -> None:
    (tmp_path / "shapes.sl").write_text(SHAPES)
    source = """\
import shapes
from shapes import Item as Thing, Pair, Point, Secret, Table, show, top

type Mine = Union[Thing, string]
type Far = shapes.Table

fn main() -> None:
    let spot: shapes.Spot = Point { x: 1 }
    print(show(spot))
    let table = Table()
    table.set('a', 2)
    print(show(table))
    print(len(Far()))
    print(len(shapes.Table()))
    print(Secret { x: 4 }.x)
    let pair: Pair = ![1, 2]
    print(pair)
    let mine: Mine = table
    print(mine is Thing)
    print(top('a', 'b'))
    print(shapes.Gate(3))
"""
    run_with_asan(tmp_path, source, "spot\ntable of 1\n0\n0\n4\n[1, 2]\ntrue\nb\n3\n")


def test_aliases_of_generic_types(tmp_path: Path) -> None:
    source = """\
class Box[T]:
    pub v: T
    fn new(self, v: T):
        self.v = v
type Names = Box[list[string]]

class More(Names):
    pub fn twice(self) -> list[string]:
        return [...self.v, ...self.v]

@derive(Default)
record Pair[A, B]:
    a: A
    b: B
type Both = Pair[int32, string]

enum Choice[T]:
    No
    Yes { v: T }
type Answer = Choice[list[int32]]
type Size = int64

fn read(answer: Answer) -> int64:
    return match answer:
        Answer.No => Size(0)
        Answer.Yes { v } => len(v)

fn main() -> None:
    print(Names(['a']).v)
    print(Names.new(['b']).v)
    print(More(['c']).twice())
    let both = Both { a: 1, b: 'x' }
    match both:
        Both { a, b } => print(`{a}{b}`)
    print(Both.default())
    print(read(Answer.Yes { v: [1, 2] }) + read(Answer.No))
    print(Size.parse('12'))
"""
    run_with_asan(tmp_path, source, "[a]\n[b]\n[c, c]\n1x\nPair { a: 0, b:  }\n2\nOk(12)\n")
