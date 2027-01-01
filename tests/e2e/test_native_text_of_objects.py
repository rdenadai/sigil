"""The text of an object is the text of its real class, whatever type the program sees it through."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import NATIVE_ONLY, run_program, run_with_asan

# Coverage: docs/examples/03-advanced/16e-text-of-values.sl

PROGRAMS = {
    "subclasses": (
        """
class Animal:
    pub legs: int32 = 4
class Dog(Animal):
    text: string
    fn new(text: string):
        self.text = text
    pub fn to_string(self) -> string:
        return `dog {self.text}`
class Cat(Animal):
    pub x: int32 = 0
class Puppy(Dog):
    fn new():
        super(`pup{1}`)
class Kitten(Cat):
    pub y: int32 = 0
protocol Legged:
    legs: int32
record Table:
    legs: int32
    name: string
fn take(x: Legged) -> None:
    print(x)
    print(`{x} {string([x])} {x.to_string()}`)
fn show(x: Stringable) -> string:
    return x.to_string()
fn text[T: Stringable](x: T) -> string:
    return `{x} {x.to_string()}`
fn main() -> None:
    let zoo: list[Animal] = [Animal(), Dog(`a{1}`), Cat(), Puppy(), Kitten()]
    print(zoo)
    for a in zoo:
        print(a)
        print(`{a} {a.to_string()} {string(a)} {show(a)} {text(a)}`)
        take(a)
    take(Table { legs: 3, name: `t{1}` })
    let o: Option[Animal] = Dog('o')
    print(o)
""",
        """\
[Animal, dog a1, Cat, dog pup1, Kitten]
Animal
Animal Animal Animal Animal Animal Animal
Animal
Animal [Animal] Animal
dog a1
dog a1 dog a1 dog a1 dog a1 dog a1 dog a1
dog a1
dog a1 [dog a1] dog a1
Cat
Cat Cat Cat Cat Cat Cat
Cat
Cat [Cat] Cat
dog pup1
dog pup1 dog pup1 dog pup1 dog pup1 dog pup1 dog pup1
dog pup1
dog pup1 [dog pup1] dog pup1
Kitten
Kitten Kitten Kitten Kitten Kitten Kitten
Kitten
Kitten [Kitten] Kitten
Table { legs: 3, name: t1 }
Table { legs: 3, name: t1 } [Table { legs: 3, name: t1 }] Table { legs: 3, name: t1 }
dog o
""",
    ),
    "generic_subclasses": (
        """
class Base[T]:
    pub v: T
    fn new(v: T):
        self.v = v
class Sub[T](Base[T]):
    fn new(v: T):
        super(v)
    pub fn to_string(self) -> string:
        return `sub {self.v}`
class Leaf(Base[int32]):
    fn new():
        super(3)
fn main() -> None:
    let a: Base[int32] = Sub[int32](1)
    let b: Base[int32] = Leaf()
    let c: Base[string] = Sub[string](`s{1}`)
    print(a)
    print(b)
    print(c)
    print(Base(1))
""",
        """\
sub 1
Leaf
sub s1
Base
""",
    ),
    "subclasses_whose_text_is_not_stringable": (
        """
effect Log:
    fn log(text: string) -> None:
        ...
class A:
    pub x: int32 = 0
class E(A):
    pub fn to_string(self) -> string & {Log}:
        perform Log.log('x')
        return 'e'
class I(A):
    pub fn to_string(self) -> string:
        return input()
class S(A):
    pub fn to_string(self, n: int32) -> string:
        return 'no'
protocol P:
    x: int32
fn main() -> None:
    let xs: list[A] = [A(), E(), I(), S()]
    print(xs)
    let p: P = E()
    print(p)
""",
        """\
[A, E, I, S]
E
""",
    ),
    "protocol_values": (
        """
protocol N:
    fn name(self) -> string
protocol M(N):
    age: int32
class C:
    pub age: int32 = 1
    pub fn name(self) -> string:
        return 'n'
record F:
    age: int32
fn main() -> None:
    let m: M = C()
    let n: N = m
    let l: list[N] = [m, C()]
    print(n)
    print(m)
    print(l)
    print(n.name())
    print(m.age)
    assert n == n
""",
        """\
C
C
[C, C]
n
1
""",
    ),
    "rows": (
        """
record F:
    age: int32
    s: string
fn show(x: {age: int32, ...}) -> None:
    print(x)
    print(x.age)
fn main() -> None:
    show(F { age: 1, s: `q{1}` })
""",
        """\
F { age: 1, s: q1 }
1
""",
    ),
    "junctions": (
        """
fn main() -> None:
    let j = any(1, 2)
    print(j)
    print(string(j))
    print(`j={j}`)
    print(string(all('a', `b{1}`)))
    print(`{any(1.5, 2.5)}`)

    print(string(any((1, `x{1}`), (2, `y{1}`))))
    print(string((j, 1)))
    print([string(any(true, false))])
""",
        """\
any(1, 2)
any(1, 2)
j=any(1, 2)
all('a', 'b1')
any(1.5, 2.5)
any((1, 'x1'), (2, 'y1'))
(any(1, 2), 1)
[any(true, false)]
""",
    ),
    "values_with_junctions": (
        """
record R:
    a: int32
protocol N:
    fn n(self) -> int32
class C:
    pub fn n(self) -> int32:
        return 1
fn main() -> None:
    print([any(1, 2)])
    let j = all(`a{1}`, `b{1}`)
    print([j, j])
    print({'a': j})
    let o: Option[any[int32, int32]] = any(1, 2)
    print(o)
    print(string(j))
    let s = `x{j}`
    print(s)
""",
        """\
[any(1, 2)]
[all('a1', 'b1'), all('a1', 'b1')]
{a: all('a1', 'b1')}
any(1, 2)
all('a1', 'b1')
xall('a1', 'b1')
""",
    ),
    "methods_that_return_an_object": (
        """
class T:
    pub text: string
    fn new(text: string):
        self.text = text
    pub fn to_string(self) -> string:
        return `<{self.text}>`
class R:
    pub items: list[T]
    fn new(items: list[T]):
        self.items = items
    pub fn get(self, i: int32) -> T:
        return self.items.get(i)
    pub fn make(self) -> T:
        return T(`new{1}`)
fn main() -> None:
    let r = R([T(`a{1}`), T(`b{2}`)])
    for i in range(2):
        print(`{r.get(i)} {r.make()} {r.items.get(i)} {r.make().text}`)
""",
        """\
<a1> <new1> <a1> new1
<b2> <new1> <b2> new1
""",
    ),
    "map_entries": (
        """
class T:
    pub text: string
    fn new(text: string):
        self.text = text
    pub fn to_string(self) -> string:
        return `<{self.text}>`
fn main() -> Result[None, PipelineError]:
    let values = {`k{1}`: T(`a{1}`)}
    print(try to_list(iter(values)))
    for entry in iter(values):
        print(`{entry}`)
    return Ok(None)
""",
        "[(k1, <a1>)]\n(k1, <a1>)\n",
    ),
}


@pytest.mark.parametrize("name", PROGRAMS)
def test_text_of(tmp_path: Path, name: str) -> None:
    source, expected = PROGRAMS[name]
    run_with_asan(tmp_path, source, expected)


def test_text_of_subclasses_from_another_module(tmp_path: Path) -> None:
    (tmp_path / "animals.sl").write_text("""module animals
export class Animal:
    pub legs: int32 = 4
export protocol Named:
    fn name(self) -> string
export fn show(a: Animal) -> None:
    print(a)
    print([a])
export fn tell(n: Named) -> None:
    print(n)
    print(`{n}`)
""")
    run_with_asan(
        tmp_path,
        """from animals import Animal, show, Named, tell
class Dog(Animal):
    text: string
    fn new(text: string):
        self.text = text
    pub fn name(self) -> string:
        return 'd'
    pub fn to_string(self) -> string:
        return `dog {self.text}`
class Cat(Animal):
    pub fn name(self) -> string:
        return 'c'
record R:
    legs: int32
fn main() -> None:
    show(Animal())
    show(Dog(`m{1}`))
    show(Cat())
    let n: Named = Dog(`n{1}`)
    tell(n)
    tell(Cat())
""",
        """\
Animal
[Animal]
dog m1
[dog m1]
Cat
[Cat]
dog n1
dog n1
Cat
Cat
""",
    )


def test_a_generic_body_shows_the_object_behind_a_protocol(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """
protocol N:
    fn n(self) -> int32
class D:
    pub fn n(self) -> int32:
        return 1
    pub fn to_string(self) -> string:
        return `dog{1}`
class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v
    pub fn show(self) -> string:
        return `{self.v}`
class Named(Box[N]):
    pub x: int32 = 0
class Wide[T](Box[T]):
    pub x: int32 = 0
fn text[T](v: T) -> string:
    return Box[T](v).show()
fn main() -> None:
    let a: N = D()
    print(text(a))
    print(Named(a).show())
    print(Wide[N](a).show())
""",
        "dog1\ndog1\ndog1\n",
    )


@NATIVE_ONLY
def test_an_assertion_in_a_generic_body_shows_the_object_behind_a_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """
protocol N:
    fn n(self) -> int32
class D:
    pub fn n(self) -> int32:
        return 1
    pub fn to_string(self) -> string:
        return 'dog'
fn same[T](a: T, b: T) -> None:
    assert a == b
fn main() -> None:
    let a: N = D()
    let b: N = D()
    same(a, b)
""",
    )
    assert "left:  dog" in result.stderr


def test_a_type_that_holds_a_stringable_type_parameter_is_stringable(tmp_path: Path) -> None:
    # Also with an enum with result types, as in docs/examples/03-advanced/15h-gadts.sl.
    run_with_asan(
        tmp_path,
        """record Rec[U]:
    a: U

enum En[U]:
    One { a: U }
    Many { items: list[U] } -> En[list[U]]
    Nil

@derive(Stringable)
class Full[U]:
    pub a: U
    fn new(self, a: U) -> None:
        self.a = a

record Pair:
    one: int32
    two: string

class Named[U: Stringable]:
    x: U
    fn new(self, x: U) -> None:
        self.x = x
    fn to_string(self) -> string:
        return `named {self.x}`

record Held[V: Stringable]:
    v: V

fn text_of[V: Stringable](v: V) -> string:
    return v.to_string()

fn hold[T: Stringable](x: T) -> Held[list[T]]:
    return Held { v: [x, x] }

fn show[T: Stringable](e: En[T]) -> string:
    return text_of(e)

fn all_of[T: Stringable & Hashable](x: T) -> None:
    print(text_of([x]))
    print(text_of({x}))
    print(text_of({x: 1}))
    print(text_of((x, 1)))
    let some: Option[T] = x
    print(text_of(some))
    let done: Result[T, string] = Ok(x)
    print(text_of(done))
    let two: array[T, 2] = ![x, x]
    print(text_of(two))
    print(text_of(Rec { a: [x] }))
    print(show(En.One { a: x }))
    print(show(En.Many { items: [x] }))
    print(text_of(Full(x)))
    print(text_of(Named(x)))
    print(text_of([Named(x)]))
    print(hold(x))
    print(hold(x).v)

fn main() -> None:
    all_of(1)
    all_of('a')
    all_of(Pair { one: 1, two: 'c' })
""",
        "\n".join(
            [
                "[1]",
                "{1}",
                "{1: 1}",
                "(1, 1)",
                "1",
                "Ok(1)",
                "[1, 1]",
                "Rec { a: [1] }",
                "One { a: 1 }",
                "Many { items: [1] }",
                "Full { a: 1 }",
                "named 1",
                "[named 1]",
                "Held { v: [1, 1] }",
                "[1, 1]",
                "[a]",
                "{a}",
                "{a: 1}",
                "(a, 1)",
                "a",
                "Ok(a)",
                "[a, a]",
                "Rec { a: [a] }",
                "One { a: a }",
                "Many { items: [a] }",
                "Full { a: a }",
                "named a",
                "[named a]",
                "Held { v: [a, a] }",
                "[a, a]",
                "[Pair { one: 1, two: c }]",
                "{Pair { one: 1, two: c }}",
                "{Pair { one: 1, two: c }: 1}",
                "(Pair { one: 1, two: c }, 1)",
                "Pair { one: 1, two: c }",
                "Ok(Pair { one: 1, two: c })",
                "[Pair { one: 1, two: c }, Pair { one: 1, two: c }]",
                "Rec { a: [Pair { one: 1, two: c }] }",
                "One { a: Pair { one: 1, two: c } }",
                "Many { items: [Pair { one: 1, two: c }] }",
                "Full { a: Pair { one: 1, two: c } }",
                "named Pair { one: 1, two: c }",
                "[named Pair { one: 1, two: c }]",
                "Held { v: [Pair { one: 1, two: c }, Pair { one: 1, two: c }] }",
                "[Pair { one: 1, two: c }, Pair { one: 1, two: c }]",
                "",
            ]
        ),
    )
