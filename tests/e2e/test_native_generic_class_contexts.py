"""Declared generic classes for docs/examples/03-advanced/20-generics.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v

fn main() -> None:
    let b: Box[int64] = Box(3)
    print(b.v)
""",
            "3\n",
            id="declaration",
        ),
        pytest.param(
            """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v

fn make() -> Box[Box[int64]]:
    return Box(Box(3))

fn main() -> None:
    let b: Box[Box[int64]] = Box(Box(4))
    print(b.v.v)
    print(make().v.v)
""",
            "4\n3\n",
            id="nested",
        ),
        pytest.param(
            """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v

fn main() -> None:
    let l: list[Box[int64]] = [Box(3)]
    for b in l:
        print(b.v)
    let joined: list[Box[int64]] = [...[Box(7)], Box(8)]
    for b in joined:
        print(b.v)
    let k = 'k'
    let m: map[string, Box[int64]] = {k: Box(4)}
    print(len(m))
    let t: tuple[Box[int64], int32] = (Box(5), 1)
    let a: array[Box[int64], 1] = ![Box(6)]
    print(a.get(0).v)
""",
            "3\n7\n8\n1\n6\n",
            id="collections",
        ),
        pytest.param(
            """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v

class Holder:
    pub b: Box[int64]
    fn new(b: Box[int64]):
        self.b = b

fn main() -> None:
    let h = Holder(Box(3))
    print(h.b.v)
    h.b := Box(4)
    print(h.b.v)
""",
            "3\n4\n",
            id="field",
        ),
        pytest.param(
            """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v

fn show(b: Box[int64] = Box(3)) -> int64:
    return b.v

fn main() -> None:
    print(show())
    print(show(Box(4)))
""",
            "3\n4\n",
            id="default",
        ),
        pytest.param(
            """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v

    fn put(self, v: T) -> None:
        self.v := v

class Kid(Box[int64]):
    fn new(v: int64):
        super(v)

fn show(b: Box[int64]) -> int64:
    return b.v

fn main() -> None:
    let i: int32 = 4
    print(show(Kid(i)))
    let b: Box[int64] = Kid(i)
    print(b.v)
    let c: Box[int64] = Box(3)
    print(c.v)
    let o: Option[Box[int64]] = c
    print(len([c, b]))
""",
            "4\n4\n3\n2\n",
            id="inherited",
        ),
        pytest.param(
            """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v

class Kid[T](Box[T]):
    fn new(v: T):
        super(v=v)

class Keep:
    pub inner: Box[int64] = Box(7)

fn main() -> None:
    let l: list[Box[int64]] = []
    l.append(Box(3))
    l.append(value=Box(4))
    print(l.get(0).v)
    let m: map[string, Box[int64]] = {}
    m.set('a', Box(5))
    print(m.get('a', Box(6)).v)
    print(m.get('b', Box(6)).v)
    let a: array[Box[int64], 1] = ![Box(1)]
    a.set(0, Box(2))
    print(a.get(0).v)
    let k: Box[int64] = Kid(9)
    print(k.v)
    let keep = Keep()
    print(keep.inner.v)
""",
            "3\n5\n6\n2\n9\n7\n",
            id="stored_and_inherited",
        ),
        pytest.param(
            """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v

fn main() -> None:
    let one: int32 = 1
    let x: Box[int64] = Box(one).v == 1 ? Box(3) : Box(4)
    print(x.v)
    let y: Box[int64] = match Box(one).v:
        1 => Box(8)
        _ => Box(9)
    print(y.v)
""",
            "3\n8\n",
            id="unrelated_operands",
        ),
    ],
)
def test_declared_type_selects_the_constructed_class(tmp_path, source, expected):
    run_with_asan(tmp_path, source, expected)


def test_a_specialized_class_interpolates(tmp_path):
    # docs/examples/01-basics/05-strings-and-interpolation.sl
    run_with_asan(
        tmp_path,
        """class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

    fn show(self) -> string:
        return `<{self}>`

    fn to_string() -> string:
        return 'box'

class Named[T](Box[T]):
    fn new(value: T):
        super(value)

class Loud(Box[string]):
    fn new():
        super('x')

    override fn to_string() -> string:
        return `loud {super.to_string()} {self.value}`

class Pair[T]:
    left: Box[T]
    right: Box[Box[T]]

    fn new(left: Box[T], right: Box[Box[T]]):
        self.left = left
        self.right = right

    fn to_string(self) -> string:
        return `({self.left}, {self.right}, {self.right.value})`

fn wrap[T](value: Box[T]) -> string:
    return `[{value}]`

fn main() -> None:
    let box = Box[int32](1)
    print(`{box} {box.show()} {wrap(box)}`)
    let named = Named[string]('n')
    print(`{named} {named.show()}`)
    let loud = Loud()
    print(`{loud} {loud.show()}`)
    let nested = Box[Box[int32]](box)
    print(`{nested} {nested.value}`)
    let pair = Pair[int32](box, nested)
    print(`{pair} {pair.left}`)
    for item in [Box[int32](1), Box[int32](2)]:
        print(`{item}`)
""",
        "box <box> [box]\nbox <box>\nloud box x <loud box x>\nbox box\n(box, box, box) box\nbox\nbox\n",
    )


def test_a_specialized_class_interpolates_with_an_effect(tmp_path):
    # docs/examples/04-expert/20-effects.sl
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

    fn to_string(self) -> string & {Choice}:
        return perform Choice.pick()

fn render[T](box: Box[T]) -> string & {Choice}:
    return `[{box}]`

fn main() -> None:
    let box = Box[int32](1)
    let once = handle render(box):
        effect Choice.pick() => resume 'picked'
    print(once)
    let twice = handle `<{box}>`:
        effect Choice.pick():
            let first: string = resume 'a'
            let second: string = resume 'b'
            return `{first}{second}`
    print(twice)
""",
        "[picked]\n<a><b>\n",
    )


_BOX = """class Item:
    pub n: int32 = 7

class Box[T]:
    pub value: T

    fn new(value: T):
        self.value = value

    pub static fn make(value: T) -> Box[T]:
        return Box[T](value)

    pub static fn zero(n: int32 = 4) -> int32:
        return n

    pub static fn pair[U](value: T, other: U) -> tuple[T, U]:
        return (value, other)

    pub fn again(self) -> Box[T]:
        return Box[T].make(self.value)

"""


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            """fn main() -> None:
    let b = Box[int32].make(3)
    print(b.value)
    print(b.again().value)
    print(Box[Item].make(Item()).value.n)
    print(Box[Box[string]].make(Box('in')).value.value)
    print(Box[list[int32]].make([1, 2]).value)
    print(Box[float64].zero())
    print(Box[Item].zero(9))
    print(Box[string].pair('a', 1))
    print(Box[int32].pair[string](1, 'b'))
    let piped = Item() |> Box[Item].make
    print(piped.value.n)
    8 |> Box[int32].pair('c') |> print
""",
            "3\n3\n7\nin\n[1, 2]\n4\n9\n(a, 1)\n(1, b)\n7\n(8, c)\n",
            id="type_arguments",
        ),
        pytest.param(
            """class Pair[A, B]:
    pub a: A
    pub b: B

    fn new(a: A, b: B):
        self.a = a
        self.b = b

    pub static fn of(a: A, b: B) -> Pair[A, B]:
        return Pair[A, B](a, b)

class IntBox(Box[int32]):
    fn new(value: int32):
        super(value)

class Second[A, B](Box[B]):
    pub a: A

    fn new(a: A, value: B):
        super(value)
        self.a = a

fn wrap[T](value: T) -> Box[T]:
    return Box[T].make(value)

fn main() -> None:
    print(Pair[Item, Box[string]].of(Item(), Box('deep')).b.value)
    print(IntBox.make(5).value)
    print(Second[int32, string].make('base').value)
    print(wrap('w').value)
    print(wrap(6).again().value)
""",
            "deep\n5\nbase\nw\n6\n",
            id="several_parameters_inheritance_and_generic_functions",
        ),
        pytest.param(
            """effect Ask:
    fn ask() -> int32:
        ...

class Later[T]:
    pub static async fn load(value: T) -> T:
        return value

    pub static fn asked(value: T) -> T & {Ask}:
        let n = perform Ask.ask()
        print(n)
        return value

async fn main() -> None:
    let text = await Later[string].load('late')
    print(text)
    let item = handle Later[Item].asked(Item()):
        effect Ask.ask() => resume 1
    print(item.n)
""",
            "late\n1\n7\n",
            id="async_and_effects",
        ),
    ],
)
def test_static_methods_of_a_specialized_class(tmp_path, source, expected):
    # docs/examples/03-advanced/20-generics.sl: `Box[int32].of(2)` calls the method of that specialization.
    run_with_asan(tmp_path, _BOX + source, expected)
