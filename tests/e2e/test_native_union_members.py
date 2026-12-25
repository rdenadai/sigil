"""Union members that are records, tuples, options, and classes, for docs/examples/03-advanced/15e-union-members.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

DECLARATIONS = """record Point:
    x: int32
    name: string

class Counter:
    count: int32

    fn new(count: int32):
        self.count = count

fn make(n: int32) -> (Union[int32, Point]):
    if n > 0:
        return Point { x: n, name: `p{n}` }
    return n

fn keep(value: Union[int32, Point]) -> (Union[int32, Point]):
    return value

"""


def test_record_member_survives_copies_reassignment_and_calls(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """fn main() -> None:
    let a: Union[int32, Point] = Point { x: 1, name: `one` }
    let b = make(2)
    let copy = a
    a := b
    a := keep(a)
    b := 5
    for i in 0..3:
        a := make(i)
        a := Point { x: i, name: `loop{i}` }
    let expected: Union[int32, Point] = Point { x: 1, name: `one` }
    let last: Union[int32, Point] = Point { x: 2, name: 'loop2' }
    print(a == last)
    print(copy == expected)
    print(keep(make(-1)) == make(-1))
    print(make(3) != make(4))
""",
        "true\ntrue\ntrue\ntrue\n",
    )


def test_tuple_member_holds_managed_elements(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let items: list[int32] = [1, 2]
    let value: Union[string, tuple[int32, string, list[int32]]] = (1, `t{1}`, items)
    let copy = value
    value := `s{2}`
    value := (3, `t{3}`, [3])
    items.append(3)
    let expected: Union[string, tuple[int32, string, list[int32]]] = (1, 't1', [1, 2])
    print(copy == expected)
    let widened: Union[string, tuple[int64, string]] = (4, `w`)
    let same: Union[string, tuple[int64, string]] = (4, 'w')
    print(widened == same)
""",
        "true\ntrue\n",
    )


def test_option_member_accepts_values_and_none(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """fn main() -> None:
    let text: Union[int32, Option[string]] = `o{1}`
    let point: Union[int32, Option[Point]] = Point { x: 1, name: `m` }
    let copy = point
    point := None
    let empty: Union[int32, Option[Point]] = None
    print(point == empty)
    point := 4
    text := None
    text := `again`
    let expected: Union[int32, Option[Point]] = Point { x: 1, name: 'm' }
    let again: Union[int32, Option[string]] = 'again'
    print(copy == expected)
    print(text == again)
""",
        "true\ntrue\ntrue\n",
    )


def test_class_member_shares_the_instance(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """fn holder() -> (Union[string, Counter]):
    return Counter(9)

fn main() -> None:
    let counter = Counter(1)
    let first: Union[int32, Counter] = counter
    let second: Union[int32, Counter] = counter
    let other: Union[int32, Counter] = Counter(1)
    print(first == second)
    print(first == other)
    first := 3
    second := Counter(2)
    let nested: Union[int32, Option[Counter]] = counter
    let pair: Union[int32, tuple[int32, Counter]] = (1, counter)
    nested := 4
    let owned = holder()
    owned := `text`
    print(counter.count)
""",
        "true\nfalse\n1\n",
    )


def test_members_in_collections_hash_and_release(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """fn main() -> None:
    let a = make(1)
    let items: list[Union[int32, Point]] = [a, make(2), make(-1)]
    items.append(make(6))
    print(len(items))
    let unique: set[Union[int32, Point]] = {a, make(1), make(-1), make(-1), make(2)}
    print(len(unique))
    let names: map[Union[int32, Point], string] = {make(2): `two`}
    names.set(make(-3), `minus`)
    print(names.get(make(2), `none`))
    print(names.get(make(9), `none`))
    let values: map[string, Union[int32, Point]] = {`k`: Point { x: 1, name: `k` }}
    values.set(`k`, 3)
    values.set(`j`, make(4))
    print(len(values))
    let mixed: list[Union[string, Counter]] = [Counter(1), `x`]
    for item in mixed:
        let copy = item
        print(copy == item)
""",
        "4\n3\ntwo\nnone\n2\ntrue\ntrue\n",
    )


def test_member_returns_early_from_a_loop(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """fn find(values: list[int32], target: int32) -> (Union[string, Point]):
    let marker: Union[string, Point] = `start`
    for value in values:
        marker := Point { x: value, name: `v{value}` }
        if value == target:
            return marker
    return `missing`

fn first(values: list[Union[int32, Point]]) -> (Union[int32, Point]):
    for value in values:
        return value
    return 0

fn main() -> None:
    print(find([1, 2, 3], 2) == find([2], 2))
    print(find([1], 5) == find([], 5))
    print(first([make(2), make(3)]) == make(2))
""",
        "true\ntrue\ntrue\n",
    )


def test_members_inside_class_fields_options_and_tuples(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """class Holder:
    value: Union[int32, Point]

    fn new(value: Union[int32, Point]):
        self.value = value

fn main() -> None:
    let holder = Holder(Point { x: 7, name: `h` })
    holder.value := 8
    holder.value := make(9)
    print(holder.value == make(9))
    let pair: tuple[Union[int32, Point], string] = (make(1), `q`)
    let (member, label) = pair
    print(member == make(1))
    let present: Option[Union[int32, Point]] = make(2)
    print((present ?? make(3)) == make(2))
    let absent: Option[Union[int32, Point]] = None
    print((absent ?? make(3)) == make(3))
""",
        "true\ntrue\ntrue\ntrue\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"), [("let first = resume value\n            return first", "1\n"), ("abort 0", "0\n")]
)
def test_class_member_operation_result_survives_resume_and_abort(tmp_path: Path, handler: str, expected: str) -> None:
    # Effect coverage for docs/examples/04-expert/20-effects.sl.
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """effect Choice:
    fn pick() -> Union[int32, Counter]:
        ...

fn consume(value: Union[int32, Counter]) -> int32:
    return 1

fn choose() -> int32 & {Choice}:
    let selected: Union[int32, Counter] = perform Choice.pick()
    return consume(selected)

fn main() -> None:
    let value: Union[int32, Counter] = Counter(1)
    let result: int32 = handle choose():
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


def test_subclass_instance_enters_base_class_member(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Base:
    count: int32

    fn new(count: int32):
        self.count = count

class Child(Base):
    fn new(count: int32):
        super(count)

fn main() -> None:
    let child = Child(1)
    let first: Union[int32, Base] = child
    let second: Union[int32, Base] = child
    let other: Union[int32, Base] = Child(2)
    print(first == second)
    print(first == other)
""",
        "true\nfalse\n",
    )


def test_record_field_copies_and_freezes_the_active_member(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """record Shape:
    at: Union[int32, Point]
    tag: Union[string, tuple[int32, list[int32]], Option[Point]]

fn main() -> None:
    let items: list[int32] = [1, 2]
    let at: Union[int32, Point] = Point { x: 1, name: `n` }
    let shape = Shape { at: at, tag: (1, items) }
    items.append(3)
    let other = Shape { at: make(2), tag: Point { x: 3, name: `o` } }
    let plain = Shape { at: 4, tag: `t` }
    print(shape == Shape { at: at, tag: (1, [1, 2]) })
    print(other == plain)
    let moved = Shape { ...other, at: 5 }
    print(moved.tag == other.tag)
    let shapes: list[Shape] = [shape, other, plain, moved]
    print(len(shapes))
""",
        "true\nfalse\ntrue\n4\n",
    )


def test_narrow_union_converts_to_a_wider_union(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """fn widen(value: Union[int32, string, Point]) -> (Union[int32, string, Point]):
    return value

fn narrow(n: int32) -> (Union[int32, string, Point]):
    return make(n)

record Shape:
    at: Union[int32, string, Point]

class Holder:
    value: Union[int32, string, Point]

    fn new(value: Union[int32, string, Point]):
        self.value = value

fn main() -> None:
    let text: Union[int32, string] = `t{1}`
    let wide_text: Union[int32, string, bool] = text
    let same_text: Union[int32, string, bool] = 't1'
    print(wide_text == same_text)
    let point = make(1)
    let wide: Union[int32, string, Point] = point
    let copy = wide
    wide := make(-2)
    wide := point
    print(widen(point) == copy)
    print(narrow(2) == widen(make(2)))
    let shapes = [Shape { at: point }, Shape { at: make(2) }]
    let holder = Holder(make(3))
    let items: list[Union[int32, string, Point]] = []
    items.append(point)
    items.append(make(4))
    let named: map[string, Union[int32, string, Point]] = {}
    named.set(`a`, point)
    named.set(`b`, make(5))
    print(len(shapes) + len(items) + len(named))
""",
        "true\ntrue\ntrue\n6\n",
    )


def test_class_fields_and_containers_accept_a_narrower_union(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """fn narrow(n: int32) -> (Union[int32, string]):
    if n > 0:
        return `n{n}`
    return n

record Shape:
    at: Union[int32, string, Point]

class Holder:
    value: Union[int32, string, Point]
    other: Union[bool, int32, string] = true

    fn new(value: Union[int32, string, Point]):
        let small = narrow(0)
        self.value = small
        self.other := narrow(1)

    fn update(self, value: Union[int32, string]) -> None:
        self.value := value

fn main() -> None:
    let n = narrow(1)
    let h = Holder(n)
    h.value := narrow(2)
    h.other := n
    h.update(narrow(3))
    h.update(n)
    let items: list[Union[int32, string, Point]] = [n]
    items.set(0, narrow(3))
    let named: map[string, Union[int32, string, Point]] = {}
    named.set('a', n)
    let s = Shape { at: n }
    let t = Shape { ...s, at: narrow(5) }
    let w: Union[int32, string, Point] = 0
    w := n
    w := narrow(6)
    let same: Union[int32, string, Point] = 'n1'
    print(h.value == same)
    let other: Union[bool, int32, string] = 'n1'
    print(h.other == other)
    print(t.at != s.at)
    print(len(items) + len(named))
""",
        "true\ntrue\ntrue\n2\n",
    )


def test_generic_class_and_record_members(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Stack[T]:
    items: list[T]

    fn new(items: list[T]):
        self.items = items

record Box[T]:
    item: T

fn main() -> None:
    let stack = Stack[string]([`a`])
    let first: Union[int32, Stack[string]] = stack
    let second: Union[int32, Stack[string]] = stack
    print(first == second)
    let boxed: Union[string, Box[string]] = Box { item: `b` }
    let same: Union[string, Box[string]] = Box { item: 'b' }
    print(boxed == same)
""",
        "true\ntrue\n",
    )


def test_union_compares_with_member_values(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        DECLARATIONS
        + """fn word(n: int32) -> (Union[int32, string]):
    if n > 0:
        return `s{n}`
    return n

fn main() -> None:
    let u: Union[int32, string] = 3
    let s: Union[int32, string] = `s{1}`
    let text = `s{1}`
    print(u == 3)
    print(3 == u)
    print(u != 3)
    print(3 != u)
    print(u == 4)
    print(u == 's1')
    print(s == text)
    print(text != s)
    print(word(1) == `s{1}`)
    print(`s{2}` != word(2))
    print(word(0) == 0)
    let big: Union[int64, string] = 3
    print(big == 3)
    let p: Union[int32, Point] = Point { x: 1, name: `p` }
    print(p == Point { x: 1, name: 'p' })
    print(Point { x: 2, name: 'p' } == p)
    let wide: Union[bool, int32, string] = 3
    print(wide == u)
    print(s != wide)
    let counter = Counter(1)
    let held: Union[int32, Counter] = counter
    let pair: Union[int32, tuple[int32, string]] = (1, `a`)
    let maybe: Union[string, Option[int32]] = None
    print(held == counter and pair == (1, 'a') and maybe == None)
""",
        "true\ntrue\nfalse\nfalse\nfalse\nfalse\ntrue\nfalse\ntrue\nfalse\ntrue\ntrue\ntrue\nfalse\ntrue\ntrue\ntrue\n",
    )


def test_union_collections_find_member_values(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let items: list[Union[int32, string]] = [1, `two`]
    let keys: set[Union[int32, string]] = {1, `k`}
    let named: map[string, Union[int32, string]] = {'a': 1}
    let wide: list[Union[bool, int32, string]] = [true, `two`]
    let narrow: Union[int32, string] = `two`
    print(1 in items)
    print(`two` in items)
    print('three' not in items)
    print(`k` in keys)
    print(named.contains(1, by=MapPart.Value))
    print(narrow in wide)
""",
        "true\ntrue\ntrue\ntrue\ntrue\ntrue\n",
    )


def test_mixed_literals_widen_members_and_unions(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let u: Union[int32, string] = `a{1}`
    let w: Union[bool, int32] = true
    let inferred = [3, `b{2}`, true]
    let declared: list[Union[bool, int32, string]] = [u, 3, true]
    let mixed = [u, w]
    let wide: list[Union[bool, float64, int32, string]] = [u, 3]
    let keys = {u, w, `a{1}`}
    let named = {u: w, 'k': 3}
    let nested: Union[int32, Union[string, bool]] = u
    let flat: Union[bool, int32, string] = nested
    print(len(inferred) + len(declared) + len(mixed) + len(wide))
    print(len(keys))
    print(len(named))
    print(declared.get(0) == mixed.get(0))
    print(flat == `a{1}` and nested == flat)
""",
        "10\n2\n2\ntrue\ntrue\n",
    )


def test_union_annotations_without_parentheses(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Tagged:
    at: Union[int32, string]

class Box:
    value: Union[int32, string]

    fn new(value: Union[int32, string]):
        self.value = value

    fn get(self) -> Union[int32, string]:
        return self.value

protocol Named:
    fn name(self) -> Union[int32, string]

fn pick(x: int32) -> Union[int32, string]:
    if x > 0:
        return `p{x}`
    return x

fn same[T](x: T) -> Union[T, string]:
    return x

fn main() -> None:
    let echo = lambda x: Union[int32, string] -> Union[int32, string] => x
    let items: list[Union[int32, string]] = [pick(1), pick(0)]
    print(pick(1) == 'p1')
    print(Box(pick(2)).get() == 'p2')
    print(same[int32](3) == 3)
    print(echo(4) == 4)
    print(Tagged { at: pick(5) }.at == pick(5))
    print(len(items))
""",
        "true\ntrue\ntrue\ntrue\ntrue\n2\n",
    )


def test_generic_record_specialized_only_as_a_union_member(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Box[T]:
    item: T

record Pair[T]:
    left: T

fn main() -> None:
    let u: Union[int32, Box[string]] = 1
    let v: Union[int32, Box[string]] = 1
    print(u == v)
    let maybe: Option[Union[int32, Pair[int64]]] = None
    print(maybe is None)
""",
        "true\ntrue\n",
    )


def test_subclass_with_own_fields_converts_to_base_and_unions(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Base:
    id: int32

    fn new(id: int32):
        self.id = id

class Derived(Base):
    name: string = `d`

    fn new(id: int32):
        super(id)

class Holder:
    item: Base

    fn new(item: Base):
        self.item = item

fn up(d: Derived) -> Base:
    return d

fn main() -> None:
    let d = Derived(3)
    let base: Base = d
    let h = Holder(d)
    h.item := Derived(4)
    let items: list[Base] = [d, Base(1)]
    let v: Union[int32, Base] = d
    print(base.id + h.item.id + up(d).id + int32(len(items)))
    print(v == v)
""",
        "12\ntrue\n",
    )


def test_a_variadic_tuple_is_a_member(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn show(v: Union[string, tuple[string, ...]]) -> None:
    match v:
        s: string => print(s)
        t: tuple[string, ...] => print(t)
fn pick(n: int32) -> Union[string, tuple[string, ...]]:
    if n == 0:
        return `p{n}`
    return (`x{n}`, `y{n}`)
fn main() -> None:
    let t: tuple[string, ...] = (`a{1}`, 'b')
    show(t)
    show((`c{1}`, 'd', 'e'))
    show(pick(0))
    show(pick(1))
    let u: Union[string, tuple[string, ...]] = t
    let w = u
    print(w == u)
    print(u == pick(1))
    u := `z{1}`
    show(u)
    if w is tuple[string, ...]:
        print(len(w))
    match w:
        (h, ...r) => print(h)
        s: string => print(s)
    let c: Union[int32, tuple[complex, ...]] = (complex(1.0, 2.0), complex(3.0, 4.0))
    match c:
        (h, ...r) => print(h)
        n: int32 => print(n)
""",
        "(a1, b)\n(c1, d, e)\np0\n(x1, y1)\ntrue\nfalse\nz1\n2\na1\n1+2i\n",
    )


def test_containers_hold_a_union_with_a_variadic_tuple(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record R:
    t: Union[int32, tuple[string, ...]]
record G[T]:
    v: Union[int32, tuple[T, ...]]
class C:
    pub t: Union[int32, tuple[string, ...]]
    fn new(t: Union[int32, tuple[string, ...]]):
        self.t = t
fn make(n: int32) -> Result[Union[int32, tuple[string, ...]], string]:
    if n == 0:
        return Err(`e{1}`)
    return Ok((`r{1}`, 'q'))
fn show(v: Union[int32, tuple[string, ...]]) -> None:
    match v:
        x: tuple[string, ...] => print(x)
        n: int32 => print(n)
fn main() -> None:
    let t: tuple[string, ...] = (`a{1}`, 'b')
    let r = R { t: t }
    print(r == R { t: 3 })
    print(r == r)
    let o: Option[Union[int32, tuple[string, ...]]] = t
    if o is tuple[string, ...]:
        print(o)
    let l: list[Union[int32, tuple[string, ...]]] = [t, 4]
    for item in l:
        show(item)
    show(C(t).t)
    show(G[string] { v: t }.v)
    match make(1):
        Ok(v) => show(v)
        Err(e) => print(e)
    match make(0):
        Ok(v) => show(v)
        Err(e) => print(e)
""",
        "false\ntrue\n(a1, b)\n(a1, b)\n4\n(a1, b)\n(a1, b)\n(r1, q)\ne1\n",
    )


def test_a_subclass_becomes_its_generic_base_in_a_union(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class G[T]:
    pub g: list[T] = []
class I(G[string]):
    pub i: int32 = 4
class J(I):
    pub j: int32 = 5
class K[U](G[list[U]]):
    pub k: int32 = 6
class P:
    pub p: int32 = 1
    pub name: string = `p {1}`
class Q(P):
    pub q: int32 = 2
class R(Q):
    pub r: int32 = 3
class H:
    pub u: Union[G[string], int32] = 1
    pub o: Option[Union[P, string]]
fn u(x: Union[G[string], int32]) -> string:
    return match x:
        a: G[string] => `g {a.g.len()}`
        n: int32 => `n {n}`
fn near(x: Union[P, G[string], string]) -> string:
    return match x:
        a: G[string] => `g {a.g.len()}`
        b: P => `p {b.p} {b.name}`
        s: string => s
fn lists(x: Union[G[list[int32]], G[string], string]) -> string:
    return match x:
        a: G[list[int32]] => `lists {a.g.len()}`
        b: G[string] => `strings {b.g.len()}`
        s: string => s
fn give() -> Union[G[string], int32]:
    let i = I()
    i.g.append(`x {1}`)
    return i
fn result(ok: bool) -> Result[Union[P, string], string]:
    if ok:
        return Ok(R())
    return Err('no')
fn generic[T](value: T) -> Union[T, string]:
    return value
fn main() -> None:
    let i = I()
    i.g.append(`y {1}`)
    print(u(i))
    print(u(J()))
    print(u(give()))
    print(near(Q()))
    print(near(R()))
    print(near(P()))
    let k = K[int32]()
    k.g.append([1])
    print(lists(k))
    print(lists(i))
    let h = H()
    h.u := i
    print(u(h.u))
    h.o := R()
    print(h.o is None)
    let items: list[Union[G[string], int32]] = [i, 2, J()]
    for item in items:
        print(u(item))
    let subs: list[I] = [i]
    let wide: list[Union[G[string], int32]] = subs
    print(u(i))
    print(wide.len())
    let maybe: Option[I] = i
    let wider: Option[Union[G[string], int32]] = maybe
    print(wider is None)
    match result(true):
        Ok(v) => print(v is P)
        Err(e) => print(e)
    let g = generic(R())
    print(g is R)
    let ui: Union[I, int32] = i
    let ug: Union[G[string], int32, bool] = ui
    print(ug is G[string])
""",
        "g 1\ng 0\ng 1\np 1 p 1\np 1 p 1\np 1 p 1\nlists 1\nstrings 1\ng 1\nfalse\n"
        "g 1\nn 2\ng 0\ng 1\n1\nfalse\ntrue\ntrue\ntrue\n",
    )


def test_an_imported_subclass_becomes_its_generic_base_in_a_union(tmp_path: Path) -> None:
    (tmp_path / "shapes.sl").write_text(
        """export class G[T]:
    pub g: list[T] = []
export class I(G[string]):
    pub i: int32 = 4
export fn count(x: Union[G[string], int32]) -> int64:
    return match x:
        a: G[string] => a.g.len()
        n: int32 => -1
"""
    )
    result = run_program(
        tmp_path,
        """import shapes
from shapes import I, count
class J(I):
    pub j: int32 = 5
fn main() -> None:
    let j = J()
    j.g.append('a')
    print(count(j))
    print(shapes.count(I()))
    let u: Union[shapes.G[string], bool] = j
    print(u is shapes.G[string])
""",
        capture_native_output=True,
    )
    assert (result.stdout, result.stderr) == ("1\n0\ntrue\n", "")


def test_union_equality_releases_a_member_literal(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn mk(n: int32) -> list[string]:
    return [`y{n}`]
record P:
    n: list[string]
class C:
    v: list[string]
    fn new(v: list[string]):
        self.v = v
fn main() -> None:
    let a: Union[int32, list[string]] = [`x{1}`]
    print(a == [`x{1}`])
    print([`x{2}`] == a)
    print(a != mk(1))
    let l = mk(2)
    print(a == l)
    let e: Union[int32, list[string]] = []
    print(e == [])
    let m: Union[int32, map[string, list[string]]] = {`k{1}`: [`x{1}`]}
    print(m == {`k{1}`: [`x{1}`]})
    let s: Union[int32, set[string]] = {`k{1}`}
    print(s == {`k{1}`})
    let t: Union[int32, tuple[string, list[string]]] = (`k{1}`, [`x{1}`])
    print(t == (`k{1}`, [`x{1}`]))
    let p: Union[int32, P] = P { n: [`x{1}`] }
    print(p == P { n: [`x{1}`] })
    let c: Union[int32, C] = C([`x{1}`])
    print(c == C([`x{1}`]))
    print(a == (1 == 1 ? [`x{1}`] : []))
""",
        "true\nfalse\ntrue\nfalse\ntrue\ntrue\ntrue\ntrue\ntrue\nfalse\ntrue\n",
    )


def test_union_equality_with_strings_numbers_and_generics(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn eq[T](a: Union[T, string], b: T) -> bool:
    return a == b
fn main() -> None:
    let u: Union[string, int32] = `a{1}`
    let v: Union[string, int32] = `a{1}`
    print(u == `a{1}`)
    print(`a{1}` != u)
    print(u == v)
    print(u == 5)
    let l: list[Union[string, int32]] = [`q{1}`, 2]
    print(l.get(0) == `q{1}`)
    print(l.get(1) == 2)
    let w: Union[string, int32, bool] = `a{1}`
    print(w == u)
    print(eq([`x{1}`], [`x{1}`]))
    print(eq(5, 5))
    let f: Union[int32, float64] = 2.0
    print(f == 2.0)
    print(f == 2)
    let n: Union[string, Option[list[string]]] = [`x{1}`]
    print(n == `x{1}`)
""",
        "true\nfalse\ntrue\nfalse\ntrue\ntrue\ntrue\ntrue\ntrue\ntrue\nfalse\nfalse\n",
    )


def test_a_collection_literal_takes_the_type_of_the_member_that_can_hold_it(tmp_path: Path) -> None:
    source = """\
type Port = int32 where value > 0
type Word = string where len(value) > 0
fn f(x: Union[list[int8], string]) -> None:
    print(x)
record R:
    a: Union[list[int8], string]
fn g() -> Option[Union[list[Port], string]]:
    return [3]
fn main() -> None:
    let z: Union[list[int64], string] = [1]
    let a: Union[list[int8], string] = [1]
    let b: Union[list[Port], string] = [1]
    let c: Union[int32, tuple[Port, bool], list[Word]] = (9, true)
    let d: Union[int32, tuple[Port, bool], list[Word]] = ['a']
    let e: Union[map[string, int8], set[Port]] = {'a': 1}
    let h: Union[map[string, int8], set[Port]] = {4}
    let i: Union[list[int8], list[Word]] = ['q']
    let j: Union[list[int8], list[Word]] = [-3]
    let k: list[Union[list[int8], string]] = [[1], 'a']
    let l: Union[tuple[int8, int8], string] = (1, 2)
    let m: Union[list[list[int8]], string] = [[1], []]
    f([1])
    let r = R { a: [1] }
    a := [2]
    k.append([5])
    print(z)
    print(b)
    print(c)
    print(d)
    print(e)
    print(h)
    print(i)
    print(j)
    print(k)
    print(l)
    print(m)
    print(r.a)
    print(a)
    let n: list[int8] = [1]
    n := [2]
    print(n)
    print(g())
"""
    expected = """\
[1]
[1]
(9, true)
[a]
{a: 1}
{4}
[q]
[-3]
[[1], a, [5]]
(1, 2)
[[1], []]
[1]
[2]
[2]
[3]
"""
    run_with_asan(tmp_path, source, "[1]\n" + expected)
