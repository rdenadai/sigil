"""The text of values inside generic, async, effectful and inherited code, and across modules."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import run_with_asan

# Coverage: docs/examples/03-advanced/16e-text-of-values.sl

PROGRAMS = {
    "generic_classes": (
        """
class Node[T: Stringable]:
    pub item: T
    fn new(item: T):
        self.item = item
    pub fn to_string(self) -> string:
        return `Node({self.item.to_string()})`
class Leaf[T]:
    pub item: T
    fn new(item: T):
        self.item = item
record Pair[A, B]:
    a: A
    b: B
fn main() -> None:
    print(Node(1))
    print(Node(`s{1}`))
    print(Node([1, 2]))
    print(Node(Node(true)))
    print(Leaf(3))
    print(Pair[int32, string] { a: 1, b: `x{1}` })
    let s: Stringable = Node(7)
    print(s)
    let l: Stringable = Leaf(7)
    print(l)
    let p: Stringable = Pair[int32, string] { a: 1, b: `x{1}` }
    print(p)
    print([Pair[int32, int32] { a: 1, b: 2 }])
""",
        """\
Node(1)
Node(s1)
Node([1, 2])
Node(Node(true))
Leaf
Pair { a: 1, b: x1 }
Node(7)
Leaf
Pair { a: 1, b: x1 }
[Pair { a: 1, b: 2 }]
""",
    ),
    "a_method_that_prints": (
        """
class Loud:
    pub fn to_string(self) -> string:
        print([1, 2])
        print(`inner {string([3])}`)
        return `L{1}`
fn main() -> None:
    print([Loud(), Loud()])
    let s = string((Loud(), 1))
    print(s)
""",
        """\
[1, 2]
inner [3]
[1, 2]
inner [3]
[L1, L1]
[1, 2]
inner [3]
(L1, 1)
""",
    ),
    "async_functions": (
        """
class Tag:
    text: string
    fn new(text: string):
        self.text = text
    pub fn to_string(self) -> string:
        return `#{self.text}`
async fn work(n: int32) -> Option[Tag]:
    let t = Tag(`x{n}`)
    print(t)
    print([t])
    return t
async fn show[T: Stringable](x: T) -> string:
    return `{x}`
async fn main() -> None:
    print(await work(1))
    let r = await work(2)
    print(`{r} {[r]}`)
    print(await show(5))
    print(await show(Tag('k')))
""",
        """\
#x1
[#x1]
#x1
#x2
[#x2]
#x2 [#x2]
5
#k
""",
    ),
    "functions_that_perform_effects": (
        """
effect Log:
    fn log(text: string) -> None:
        ...
class Noisy:
    pub fn to_string(self) -> string & {Log}:
        perform Log.log('noisy')
        return `N{1}`
class Quiet:
    pub fn to_string(self) -> string:
        return `Q{1}`
fn work() -> int32 & {Log}:
    let n = Noisy()
    let q = Quiet()
    print(n)
    print(string(n))
    print(q)
    print([q])
    perform Log.log(string([q]))
    let five = 5
    perform Log.log(five.to_string())
    print(`{n} {[q]}`)
    print(Quiet().to_string())
    return 1
fn main() -> None:
    let r = handle work():
        effect Log.log(x):
            print(`log {x}`)
            return resume None
    print(r)
""",
        """\
log noisy
N1
log noisy
N1
Q1
[Q1]
log [Q1]
log 5
log noisy
N1 [Q1]
Q1
1
""",
    ),
    "generic_functions_that_perform_effects": (
        """
effect Log:
    fn log(text: string) -> None:
        ...
record P:
    s: string
fn show[T: Stringable](x: T) -> string & {Log}:
    perform Log.log(`{x}`)
    perform Log.log(x.to_string())
    print(x)
    return string(x)
fn work() -> string & {Log}:
    return show(P { s: `a{1}` })
fn main() -> None:
    let r = handle show(P { s: `a{1}` }):
        effect Log.log(x):
            print(`log {x}`)
            return resume None
    print(r)
""",
        """\
log P { s: a1 }
log P { s: a1 }
P { s: a1 }
P { s: a1 }
""",
    ),
    "resumed_functions": (
        """
effect Log:
    fn log(text: string) -> Option[int32]:
        ...
record P:
    s: string
fn work(p: P) -> string & {Log}:
    let a = perform Log.log(`{p}`)
    print(a)
    let b = perform Log.log(string([p]))
    print(`{b} {p} {[p]}`)
    return p.to_string()
fn main() -> None:
    let r = handle work(P { s: `a{1}` }):
        effect Log.log(x):
            print(`log {x}`)
            return resume 4
    print(r)
""",
        """\
log P { s: a1 }
4
log [P { s: a1 }]
4 P { s: a1 } [P { s: a1 }]
P { s: a1 }
""",
    ),
    "loops": (
        """
record P:
    s: string
fn main() -> None:
    for i in range(3):
        let p = P { s: `v{i}` }
        print(p)
        let o: Option[P] = p
        print(o)
        print(string(o))
""",
        """\
P { s: v0 }
P { s: v0 }
P { s: v0 }
P { s: v1 }
P { s: v1 }
P { s: v1 }
P { s: v2 }
P { s: v2 }
P { s: v2 }
""",
    ),
    "self": (
        """
class A:
    pub x: int32 = 0
    pub fn show(self) -> None:
        print(self)
        print(`{self}`)
        print(self.to_string())
        print(string(self))
class B:
    pub a: A = A()
    pub n: Option[int32] = 1
    pub fn to_string(self) -> string:
        return `B {self.a} {self.n} {self.n.to_string()}`
fn main() -> None:
    A().show()
    print(B())
    print(B().a)
    print(B().a.to_string())
    print(B().n)
""",
        """\
A
A
A
A
B A 1 1
A
A
1
""",
    ),
    "abstract_classes": (
        """
abstract class Shape:
    pub fn area(self) -> int32:
        pass
    pub fn to_string(self) -> string:
        return `shape {self.area()}`
class Sq(Shape):
    pub override fn area(self) -> int32:
        return 4
abstract class Q:
    pub x: int32 = 1
class R(Q):
    pub y: int32 = 1
fn main() -> None:
    let s: Shape = Sq()
    print(s)
    print([s])
    print(Sq())
    let q: Q = R()
    print([q])
    print(`{q}`)
    print(q.to_string())
""",
        """\
shape 4
[shape 4]
shape 4
[R]
R
R
""",
    ),
    "subclasses": (
        """
class A:
    pub x: int32 = 0
class B(A):
    pub fn to_string(self) -> string:
        return `b{1}`
fn main() -> None:
    let a: A = B()
    print(a)
    print([a])
    print(`{a} {B()}`)
    let s: Stringable = B()
    print(s)
""",
        """\
b1
[b1]
b1 b1
b1
""",
    ),
    "pattern_bindings": (
        """
record P:
    s: string
fn f(o: Option[P]) -> string:
    return match o:
        None => 'none'
        p => p.to_string()
fn text(p: P) -> string:
    return p.to_string()
fn try_it(xs: list[P]) -> Result[list[string], PipelineError]:
    return xs |> transform(text) |> to_list()
fn g(o: Option[P]) -> string:
    return `no {o}`
fn main() -> None:
    print(f(P { s: `a{1}` }))
    print(f(None))
    print(g(P { s: `a{1}` }))
    print(g(None))
    let xs = [P { s: `q{1}` }, P { s: `w{1}` }]
    print(xs.get(0))
    print(xs.get(1).to_string())
    print(string(xs.get(1)))
    print(xs.get(1).s)
    print(try_it(xs))
    for x in xs:
        print(x)
""",
        """\
P { s: a1 }
none
no P { s: a1 }
no None
P { s: q1 }
P { s: w1 }
P { s: w1 }
w1
Ok([P { s: q1 }, P { s: w1 }])
P { s: q1 }
P { s: w1 }
""",
    ),
    "private_methods": (
        """
class Temperature:
    degrees: int32
    fn new(degrees: int32):
        self.degrees = degrees
    fn to_string() -> string:
        return `{self.degrees} C`
fn show[T: Stringable](x: T) -> string:
    return `{x} {string(x)}`
fn main() -> None:
    let today = Temperature(21)
    print(`now: {today}`)
    print([today])
    print(today)
    print(show(today))
    print(string(today))
    let s: Stringable = today
    print(s)
""",
        """\
now: 21 C
[21 C]
21 C
21 C 21 C
21 C
21 C
""",
    ),
}


@pytest.mark.parametrize("name", PROGRAMS)
def test_text_in(tmp_path: Path, name: str) -> None:
    source, expected = PROGRAMS[name]
    run_with_asan(tmp_path, source, expected)


def test_text_of_types_from_another_module(tmp_path: Path) -> None:
    (tmp_path / "shapes.sl").write_text("""module shapes
export record Point:
    x: int32
    name: string
export class Tag:
    text: string
    fn new(text: string):
        self.text = text
    pub fn to_string(self) -> string:
        return `#{self.text}`
export class Plain:
    pub x: int32 = 0
export class Wrap[T]:
    pub held: T
    fn new(held: T):
        self.held = held
    pub fn to_string(self) -> string:
        return `Wrap {self.held}`
export fn make(x: int32) -> Point:
    return Point { x: x, name: `made {x}` }
export fn show[T: Stringable](value: T) -> string:
    return `[{value}] {string(value)} {value.to_string()}`
""")
    run_with_asan(
        tmp_path,
        """from shapes import Point, Tag, Plain, make, show, Wrap
fn here[T: Stringable](value: T) -> string:
    return `<{value}>`
fn main() -> None:
    print(make(3))
    print(Point { x: 1, name: `n{1}` })
    print(Tag(`t{1}`))
    print(Plain())
    print([Tag('a'), Tag('b')])
    print(show(Tag('z')))
    print(show(4))
    print(show(make(1)))
    print(here(Tag('q')))
    print(here(Plain()))
    print(here(Wrap(Tag('w'))))
    print(here([make(2)]))
    let s: Stringable = Plain()
    print(s)
""",
        """\
Point { x: 3, name: made 3 }
Point { x: 1, name: n1 }
#t1
Plain
[#a, #b]
[#z] #z #z
[4] 4 4
[Point { x: 1, name: made 1 }] Point { x: 1, name: made 1 } Point { x: 1, name: made 1 }
<#q>
<Plain>
<Wrap #w>
<[Point { x: 2, name: made 2 }]>
Plain
""",
    )


def test_text_of_self_in_generic_classes(tmp_path: Path) -> None:
    (tmp_path / "shapes.sl").write_text("""module shapes
export class Crate[T]:
    pub value: T
    fn new(value: T):
        self.value = value
    pub fn show(self) -> string:
        print(self)
        print([self])
        return `<{self}> {self.to_string()} {string(self)}`
""")
    run_with_asan(
        tmp_path,
        """from shapes import Crate
class Box[T]:
    pub value: T
    fn new(value: T):
        self.value = value
    pub fn show(self) -> string:
        print(self)
        print([self])
        return `<{self}> {self.to_string()} {string(self)}`
    pub fn to_string(self) -> string:
        return `box {self.value}`
class Plain[T]:
    pub value: T
    fn new(value: T):
        self.value = value
    pub fn show(self) -> string:
        print(self)
        print([self])
        return `<{self}> {self.to_string()} {string(self)}`
class Sub(Plain[string]):
    fn new():
        super(`s{1}`)
fn main() -> None:
    print(Box(1).show())
    print(Box(`a{1}`).show())
    print(Plain(1).show())
    print(Plain(`a{1}`).show())
    print(Plain(Box(2)).show())
    print(Sub().show())
    print(Crate(3).show())
    print(Crate(`c{1}`).show())
""",
        """\
box 1
[box 1]
<box 1> box 1 box 1
box a1
[box a1]
<box a1> box a1 box a1
Plain
[Plain]
<Plain> Plain Plain
Plain
[Plain]
<Plain> Plain Plain
Plain
[Plain]
<Plain> Plain Plain
Sub
[Sub]
<Sub> Sub Sub
Crate
[Crate]
<Crate> Crate Crate
Crate
[Crate]
<Crate> Crate Crate
""",
    )


def test_text_member_of_a_value_that_holds_a_type_parameter(tmp_path: Path) -> None:
    source = """class Money:
    pub cents: int32 = 5
    pub fn to_string() -> string:
        return `{self.cents} cents`
enum W[T]:
    N { v: T }
    Empty
record Pair[T]:
    a: T
    b: T
fn show[T: Stringable](v: T) -> string:
    let e: W[T] = W[T].Empty
    let o: Option[T] = v
    return `{[v].to_string()} {(v, 1).to_string()} {e.to_string()} {W[T].Empty.to_string()} {o.to_string()}`
fn pair[T: Stringable](v: T) -> string:
    let p = Pair { a: v, b: v }
    let n = W[T].N { v: v }
    return `{p.to_string()} {n.to_string()}`
fn any_of[T](v: T) -> string:
    return [v].to_string()
fn outer[T: Stringable](v: T) -> string:
    return any_of((v, v))
class Holder[T: Stringable]:
    pub items: list[T]
    pub fn new(items: list[T]):
        self.items = items
    pub fn text() -> string:
        return self.items.to_string()
fn main() -> None:
    print(show(1))
    print(show(Money()))
    print(outer(Money()))
    print(outer('a'))
    print(Holder([Money()]).text())
    let gone: Option[int32] = None
    print(show(gone))
    print(pair(gone))
    print(pair(1))
"""
    expected = (
        "[1] (1, 1) Empty Empty 1\n"
        "[5 cents] (5 cents, 1) Empty Empty 5 cents\n"
        "[(5 cents, 5 cents)]\n[(a, a)]\n[5 cents]\n"
        "[None] (None, 1) Empty Empty None\nPair { a: None, b: None } N { v: None }\nPair { a: 1, b: 1 } N { v: 1 }\n"
    )
    run_with_asan(tmp_path, source, expected)
