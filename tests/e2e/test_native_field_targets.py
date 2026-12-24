"""Assignments to a field of a value that another field, a call or a module holds."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

CLASSES = """class Leaf:
    pub name: string = 'leaf'
    pub n: int32 = 1
    pub ratio: float64 = 1.0
    pub items: list[int32]
    pub maybe: Option[int32]

    fn new(items: list[int32]):
        self.items = items

class Inner:
    pub leaf: Leaf

    fn new(leaf: Leaf):
        self.leaf = leaf
        self.leaf.n := 10
        leaf.name := `new {leaf.n}`

class Outer:
    pub inner: Inner

    fn new(inner: Inner):
        self.inner = inner

    fn get(self) -> Inner:
        return self.inner

    fn put(self) -> None:
        self.inner.leaf.name := `put {self.inner.leaf.name}`
        self.inner.leaf.n += 5

    fn swap(self) -> string:
        self.inner := Inner(Leaf([9]))
        return `swapped {1}`

fn build() -> Outer:
    return Outer(Inner(Leaf([1])))

"""


def test_nested_fields_are_replaced(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/11-classes.sl
    run_with_asan(
        tmp_path,
        CLASSES
        + """fn fail() -> Result[string, string]:
    return Err(`bad {1}`)

fn attempt(outer: Outer) -> Result[string, string]:
    outer.get().leaf.name := try fail()
    return Ok('no')

fn main() -> None:
    let outer = build()
    print(outer.inner.leaf.name)
    outer.put()
    print(`{outer.inner.leaf.name} {outer.inner.leaf.n}`)
    outer.inner.leaf.n++
    outer.get().leaf.n--
    outer.get().leaf.n *= 2
    outer.inner.leaf.ratio += 1.5
    outer.inner.leaf.items := [1, 2]
    outer.inner.leaf.maybe := 4
    print(`{outer.inner.leaf.n} {outer.inner.leaf.ratio} {outer.inner.leaf.maybe ?? 0}`)
    print(outer.inner.leaf.items)
    let old = outer.inner
    outer.inner.leaf.name := outer.swap()
    print(`{old.leaf.name}, {outer.inner.leaf.name}`)
    match attempt(outer):
        Ok(text) => print(text)
        Err(text) => print(text)
    let kind = 1
    outer.inner.leaf.name := match kind:
        1 => `one {kind}`
        _ => 'other'
    print(outer.inner.leaf.name)
    outer.inner.leaf := Leaf([7])
    print(outer.inner.leaf.items)
    build().inner.leaf.name := `dropped {2}`
""",
        "new 10\nput new 10 15\n30 2.5 4\n[1, 2]\nswapped 1, new 10\nbad 1\none 1\n[7]\n",
    )


def test_a_constructor_replaces_fields_of_other_objects(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Leaf:
    pub name: string = 'leaf'

class Holder:
    pub name: string
    pub leaf: Leaf

    fn new(name: string, leaf: Leaf):
        leaf.name := `first {name}`
        leaf.name := `second {name}`
        self.leaf = leaf
        self.leaf.name := `{self.leaf.name} third`
        self.name = name

fn main() -> None:
    let holder = Holder(`h {1}`, Leaf())
    print(`{holder.name}, {holder.leaf.name}`)
""",
        "h 1, second h 1 third\n",
    )


def test_nested_fields_of_generic_and_protocol_values(tmp_path: Path) -> None:
    # docs/examples/03-advanced/16-protocols.sl
    run_with_asan(
        tmp_path,
        """class Box[T]:
    pub item: T

    fn new(item: T):
        self.item = item

class Pair[T]:
    pub box: Box[T]

    fn new(box: Box[T]):
        self.box = box

    fn put(self, value: T) -> None:
        self.box.item := value

fn put[T](pair: Pair[T], value: T) -> None:
    pair.box.item := value

class Point:
    pub x: int32 = 1

protocol HasX:
    x: int32

fn main() -> None:
    let pair = Pair(Box[string]('a'))
    pair.put(`b {1}`)
    print(pair.box.item)
    put(pair, `c {2}`)
    print(pair.box.item)
    let point: HasX = Point()
    let holder = Box[HasX](point)
    let outer = Box[Box[HasX]](holder)
    outer.item.item.x := 5
    outer.item.item.x += 2
    outer.item.item.x++
    print(point.x)
""",
        "b 1\nc 2\n8\n",
    )


def test_nested_fields_in_effectful_async_and_captured_code(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl
    run_with_asan(
        tmp_path,
        CLASSES
        + """effect Ask:
    fn ask() -> string:
        ...

let shared = build()

fn work(outer: Outer) -> string & {Ask}:
    let first = perform Ask.ask()
    outer.inner.leaf.name := `{first}!`
    outer.inner.leaf.n += 3
    outer.inner.leaf.items := [2]
    let second = perform Ask.ask()
    return `{outer.inner.leaf.name} {outer.inner.leaf.n} {second}`

async fn load() -> string:
    return `loaded {1}`

async fn main() -> None:
    let outer = build()
    let answer = handle work(outer):
        effect Ask.ask() => resume `asked {1}`
    print(answer)
    outer.inner.leaf.name := await load()
    print(outer.inner.leaf.name)
    fn bump() -> None:
        outer.inner.leaf.n := 20
        outer.inner.leaf.n++
    bump()
    print(outer.inner.leaf.n)
    shared.inner.leaf.name := `shared {1}`
    print(shared.inner.leaf.name)
""",
        "asked 1! 13 asked 1\nloaded 1\n21\nshared 1\n",
    )


def test_fields_of_a_module_variable(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/12-modules.sl
    (tmp_path / "state.sl").write_text(
        """export class Leaf:
    pub n: int32 = 1
    pub name: string = 'a'
    hidden: int32 = 1

export class Holder:
    pub leaf: Leaf = Leaf()
    pub n: int32 = 2

export let holder = Holder()
"""
    )
    result = run_program(
        tmp_path,
        """import state

fn main() -> None:
    state.holder.n := 5
    state.holder.n += 1
    state.holder.leaf.n++
    state.holder.leaf.name := `b {1}`
    print(`{state.holder.n} {state.holder.leaf.n} {state.holder.leaf.name}`)
""",
        capture_native_output=True,
    )
    assert (result.stdout, result.stderr) == ("6 2 b 1\n", "")
    private = run_program(tmp_path, "import state\n\nfn main() -> None:\n    state.holder.leaf.hidden := 1\n")
    assert "error[E0368]: Cannot access private attribute 'hidden'" in private.stderr


def test_a_target_is_read_before_a_value_that_suspends(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> int32:
        ...
class L:
    pub n: int32 = 1
    pub s: string = 's'
class B:
    pub l: L = L()
    pub m: int32 = 1
fn assign(b: B) -> int32 & {Ask}:
    b.l.n := perform Ask.ask()
    return b.l.n
fn compound(b: B) -> int32 & {Ask}:
    b.l.n += perform Ask.ask()
    b.m += perform Ask.ask()
    let x = 10
    x -= perform Ask.ask()
    x += (perform Ask.ask()) * 2
    return x
fn call(b: B) -> int32 & {Ask}:
    let v = inner(b)
    b.m += v
    return b.m
fn inner(b: B) -> int32 & {Ask}:
    return perform Ask.ask()
fn loops(b: B) -> int32 & {Ask}:
    for i in 0..2:
        b.l.n += perform Ask.ask()
        if i == 1:
            b.m += perform Ask.ask()
    return b.m
fn inclause(b: B) -> int32 & {Ask}:
    let r = handle inner(b):
        effect Ask.ask():
            b.m += perform Ask.ask()
            b.l.n := perform Ask.ask()
            return resume 1
    return b.m
fn run(f: Callable[B, int32] & {Ask}, name: string) -> None:
    let b = B()
    let old = b.l
    let r = handle f(b):
        effect Ask.ask():
            b.l := L()
            b.l.n := 100
            b.m := 50
            return resume 5
    print(`{name} {r} {old.n} {b.l.n} {b.m}`)
fn main() -> None:
    run(assign, 'assign')
    run(compound, 'compound')
    run(call, 'call')
    run(loops, 'loops')
    run(inclause, 'inclause')
""",
        "assign 100 5 100 50\ncompound 15 6 100 50\ncall 55 1 100 55\nloops 55 6 100 55\ninclause 50 1 100 50\n",
    )


def test_native_closures_assign_the_fields_of_a_captured_object(tmp_path: Path) -> None:
    # docs/examples/01-basics/07c-local-functions-captures-and-generics.sl
    run_with_asan(
        tmp_path,
        """protocol HasN:
    n: int32

class Part:
    pub c: int32 = 1
    pub s: list[int32] = [1]

class K:
    pub n: int32 = 1
    pub s: string = 'a'
    pub xs: list[int32] = [1]
    pub z: complex = complex(1.0, 2.0)
    pub part: Part = Part()
    pub o: Option[string]
    pub u: Union[int32, string] = 1

    pub fn bump(self) -> int32:
        fn inner(w: int32) -> int32:
            self.n := w
            self.n += 1
            self.part.c := 9
            return self.n
        return inner(5)

fn main() -> None:
    let k = K()
    let q: HasN = k
    fn g(w: int32) -> int32:
        k.n := w
        k.n += 2
        k.n++
        k.s := `b{w}`
        k.xs := [w, w]
        k.z += complex(1.0, 1.0)
        k.o := `o{w}`
        k.u := `u{w}`
        k.part.s := [w]
        k.part := Part()
        k.part.c += w
        k.part.c++
        return k.n
    print(g(2))
    print(k.n)
    print(k.s)
    print(k.xs)
    print(k.z)
    print(k.o ?? 'none')
    print(k.part.c)
    let set_n = lambda x: int32 -> int32 => k.n := x
    print(set_n(40))
    fn through(w: int32) -> int32:
        q.n := w
        q.n += 1
        return q.n
    print(through(7))
    fn outer(w: int32) -> None:
        fn deep(v: int32) -> None:
            k.s := `deep {v}`
        deep(w)
    outer(3)
    print(k.s)
    print(k.bump())
    print(k.part.c)
""",
        "5\n5\nb2\n[2, 2]\n2+3i\no2\n4\n40\n8\ndeep 3\n6\n9\n",
    )


def test_native_async_and_handling_closures_assign_captured_fields(tmp_path: Path) -> None:
    # docs/examples/01-basics/07c-local-functions-captures-and-generics.sl
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask(n: int32) -> int32:
        ...

class K:
    pub n: int32 = 1
    pub s: string = 'a'

fn add(a: int32) -> int32 & {Ask}:
    return perform Ask.ask(a)

async fn fetch(n: int32) -> int32:
    return n

async fn main() -> None:
    let k = K()
    let base = 5
    async fn bump(w: int32) -> int32:
        k.n := await fetch(w)
        k.n += 1
        k.s := `s{w}`
        return k.n
    print(await bump(4))
    print(k.s)
    fn go(w: int32) -> int32:
        k.n := handle add(w):
            effect Ask.ask(n) => resume n * 3 + base
        k.s := `go{w}`
        return k.n
    print(go(2))
    print(k.s)
""",
        "5\ns4\n11\ngo2\n",
    )


def test_a_captured_object_of_a_tuple_cannot_change(tmp_path: Path) -> None:
    source = """
class K:
    pub n: int32 = 1

fn main() -> None:
    let k = K()
    let held = (k, 1)
    let (kept, _) = held
    fn free(w: int32) -> None:
        k.n := w
    fn frozen(w: int32) -> None:
        kept.n := w
    free(2)
    print(k.n)
    frozen(3)
    print('changed')
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    message = "cannot change a frozen object\n  --> program.sl:12:16\n"
    assert (result.returncode, result.stdout, result.stderr) == (1, "2\n", message)
