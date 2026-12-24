"""Members of a junction that a field of another object holds."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

CLASSES = """class Box:
    pub n: int32
    pub s: string
    fn new(n: int32, s: string):
        self.n = n
        self.s = s
    fn get(self) -> int32:
        return self.n
    fn plus(self, m: int32) -> string:
        return `{self.n + m}`
class Part:
    pub b: Box
    fn new(b: Box):
        self.b = b
class Keeper:
    pub each: any[Box]
    pub parts: all[Part]
    fn new(each: any[Box], parts: all[Part]):
        self.each = each
        self.parts = parts
    fn show(self) -> None:
        print(self.each.n)
        print(self.each.s)
class Outer:
    pub k: Keeper
    fn new(k: Keeper):
        self.k = k
record Row:
    each: any[Box]
fn bx(n: int32) -> Box:
    return Box(n, `s{n}`)
fn mk(n: int32) -> Keeper:
    return Keeper(any(bx(n), bx(n + 1)), all(Part(bx(3)), Part(bx(4))))
let G: Keeper = mk(1)
fn replace_keeper() -> int32:
    G := mk(7)
    return 1
fn replace_junction() -> int32:
    G.each := any(bx(5), bx(6))
    return 1
fn same(x: any[string], n: int32) -> any[string]:
    return x
"""


def test_reads_and_calls_through_a_field(tmp_path: Path) -> None:
    # Coverage: docs/examples/03-advanced/18-junctions.sl
    run_with_asan(
        tmp_path,
        CLASSES
        + """fn main() -> None:
    let d = mk(1)
    print(d.each.n)
    print(d.each.get())
    d.show()
    let o = Outer(mk(1))
    print(o.k.each.plus(2))
    let r = Row { each: any(bx(1), bx(2)) }
    print(r.each.s)
    print(d.parts.b.n)
    print(d.parts.b.plus(3))
    let read = lambda k: Keeper => k.each.s
    print(read(mk(2)))
    if d.each.n == 2:
        print('two')
""",
        """any(1, 2)
any(1, 2)
any(1, 2)
any('s1', 's2')
any('3', '4')
any('s1', 's2')
all(3, 4)
all('6', '7')
any('s2', 's3')
two
""",
    )


def test_writes_through_a_field(tmp_path: Path) -> None:
    # Coverage: docs/examples/03-advanced/18-junctions.sl
    run_with_asan(
        tmp_path,
        CLASSES
        + """fn main() -> None:
    let d = mk(1)
    d.each.n := 5
    print(d.each.n)
    d.each.n += 1
    print(d.each.n)
    d.parts.b.s := `new {1}`
    print(d.parts.b.s)
    G.each.n := replace_keeper()
    print(G.each.n)
""",
        "any(5, 5)\nany(6, 6)\nall('new 1', 'new 1')\nany(7, 8)\n",
    )


def test_result_of_a_member_has_one_owner(tmp_path: Path) -> None:
    # Coverage: docs/examples/03-advanced/18-junctions.sl
    run_with_asan(
        tmp_path,
        CLASSES
        + """fn main() -> None:
    let d = mk(1)
    let s = d.each.s
    s := d.each.s
    d.each.s
    let (x, y) = (d.each.s, 1)
    let l = [d.each.s]
    print(1 == 1 ? d.each.s : s)
    let r = match 1:
        1 => d.each.s
        _ => s
    print(r)
    let e = d.each
    print(match 1:
        1 => e.s
        _ => s)
    print(same(G.each.s, replace_keeper()))
    print(G.each.plus(replace_junction()))
    print(G.each.n)
""",
        """any('s1', 's2')
any('s1', 's2')
any('s1', 's2')
any('s1', 's2')
any('8', '9')
any(5, 6)
""",
    )


def test_a_junction_read_through_a_field_is_released(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Box:
    pub n: int32
    pub s: string

    fn new(n: int32, s: string):
        self.n = n
        self.s = s

class Desk:
    pub each: any[Box]

    fn new(each: any[Box]):
        self.each = each

class Label:
    pub s: any[string] = any('x')

fn main() -> None:
    let d = Desk(any(Box(1, `a{1}`), Box(2, `b{2}`)))
    let h = Label()
    h.s := d.each.s
    print(h.s := d.each.s)
    h.s := h.s
    print(h.s)
    print(match d.each.n:
        _ => 1
    )
""",
        "any('a1', 'b2')\nany('a1', 'b2')\n1\n",
    )
