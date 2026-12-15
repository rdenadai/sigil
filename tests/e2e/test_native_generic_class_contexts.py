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
    let k = 'k'
    let m: map[string, Box[int64]] = {k: Box(4)}
    print(len(m))
    let t: tuple[Box[int64], int32] = (Box(5), 1)
    let a: array[Box[int64], 1] = ![Box(6)]
    print(a.get(0).v)
""",
            "3\n1\n6\n",
            id="collections",
        ),
        pytest.param(
            """class Box[T]:
    pub v: T
    fn new(v: T):
        self.v = v

fn main() -> None:
    let o: Option[Box[int64]] = Box(3)
    match o:
        _ => print(1)
""",
            "1\n",
            id="option",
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
    ],
)
def test_declared_type_selects_the_constructed_class(tmp_path, source, expected):
    run_with_asan(tmp_path, source, expected)
