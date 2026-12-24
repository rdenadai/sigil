"""Generic functions and classes over records with bounded type parameters: docs/examples/03-advanced/20-generics.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_records_with_bounds_in_signatures(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """
protocol Priced:
    cost: int32

record Tag:
    n: int32
    cost: int32 = 2

record Shown[T: Stringable]:
    value: T

record Outer[T: Stringable]:
    inner: Shown[T]
    more: Option[Shown[T]]

record Both[T: Stringable & Priced]:
    value: T

record Pair[A: Stringable, B: Priced]:
    left: A
    right: B

class Item:
    pub n: int32 = 4

    pub fn price(self) -> int32:
        return self.n

    pub fn to_string(self) -> string:
        return `item {self.n}`

class Box:
    pub fn first(self) -> string:
        return 'first'

class Holder[T: Stringable]:
    pub shown: Shown[T]

    pub fn new(shown: Shown[T]):
        self.shown = shown

    pub fn get(self) -> Shown[T]:
        return self.shown

    pub fn swap[U: Stringable](self, other: Shown[U]) -> Shown[U]:
        return other

class Sub[T: Stringable](Holder[T]):
    pub fn new(shown: Shown[T]):
        super(shown)

fn text[T: Stringable](s: Shown[T]) -> string:
    return s.value.to_string()

fn outer[T: Stringable](o: Outer[T]) -> string:
    return text(o.inner)

fn both[T: Stringable & Priced](b: Both[T]) -> string:
    return `{b.value.to_string()} {b.value.cost}`

fn weaker[T: Stringable & Priced](b: Shown[T]) -> string:
    return text(b)

fn order[T: Priced & Stringable](b: Both[T]) -> Both[T]:
    return b

fn pair[B: Priced, A: Stringable](p: Pair[A, B]) -> string:
    return `{p.left.to_string()} {p.right.cost}`

fn many[T: Stringable](items: list[Shown[T]]) -> list[string]:
    let out: list[string] = []
    for item in items:
        out.append(text(item))
    return out

fn make[T: Stringable](value: T) -> Shown[T]:
    let s: Shown[T] = Shown { value: value }
    return s

fn call[T: Stringable](f: Callable[Shown[T], string], s: Shown[T]) -> string:
    return f(s)

async fn later[T: Stringable](s: Shown[T]) -> string:
    return text(s)

fn gen[T: Stringable](s: Shown[T]) -> Iterator[Shown[T]]:
    yield s

async fn main() -> Result[None, PipelineError]:
    print(text(Shown { value: 3 }))
    print(outer(Outer { inner: Shown { value: 'x' }, more: None }))
    print(outer(Outer { inner: Shown { value: 'x' }, more: Shown { value: 'y' } }))
    print(many([make(1.5), make(2.5)]))
    print(call(lambda s: Shown[int32] -> string => `<{s.value}>`, make(4)))
    print(await later(make(true)))
    for s in gen(make('g')):
        print(s)
    let h = Holder(make(5))
    print(h.get())
    print(h.swap(make('u')))
    print(Sub(make(6)).get())
    print(both(Both { value: Tag { n: 7 } }))
    print(weaker(Shown { value: Tag { n: 8 } }))
    print(order(Both { value: Tag { n: 9 } }).value.cost)
    print(pair(Pair { left: 1, right: Tag { n: 2 } }))
    fn inner[T: Stringable](s: Shown[T]) -> string:
        return s.value.to_string()
    print(inner(make('local')))
    return Ok(None)
""",
        """3
x
x
[1.5, 2.5]
<4>
true
Shown { value: g }
Shown { value: 5 }
Shown { value: u }
Shown { value: 6 }
Tag { n: 7, cost: 2 } 2
Tag { n: 8, cost: 2 }
2
1 2
local
""",
    )
