"""`super.add(any(1, 2))` and a call on a value of type `T: Protocol` run once for each member of the junction."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

SUPER = """protocol Named:
    fn name(self) -> string

class Tag:
    pub text: string

    fn new(text: string):
        self.text = text

    pub fn name(self) -> string:
        return `{self.text}!`

class Base[X]:
    pub seen: list[X] = []

    pub fn add(self, item: X, mark: string = '-') -> string:
        self.seen.append(item)
        return `{item}{mark}`

    pub fn both[Y](self, item: X, other: Y) -> string:
        return `{item}/{other}`

    pub fn say(self, named: Named, size: int64) -> string:
        return `{named.name()}{size}`

    pub fn half(self, size: Option[int64] = None) -> int64:
        return size ?? 7

class Child[X](Base[X]):
    pub override fn add(self, item: X, mark: string = '-') -> string:
        return 'the method of the child'

    pub fn go(self, a: X, b: X) -> None:
        print(super.add(any(a, b)))
        print(super.add(mark = all('x', 'y'), item = a))
        print(super.add(any(any(a, b), b)))
        print(any(a, b) |> super.add)
        print(self.seen)
        print(super.both(any(a, b), 3))
        print(super.say(any(Tag('t'), Tag('u')), 5))
        print(super.say(Tag('t'), any(5, 6)))
        print(super.half(any(1, 2)))
        let pair = (any(a, b), '+')
        print(super.add(...pair))

fn main() -> None:
    Child[string]().go('a', 'b')
"""

BOUND = """protocol Named:
    fn name(self) -> string
    fn named(self, size: int32) -> string

protocol Adder(Named):
    fn add(self, size: int64, by: Option[Named] = None) -> string
    fn same(self, other: Self) -> bool

class Sum:
    pub total: int64 = 0

    pub fn name(self) -> string:
        return `sum {self.total}`

    pub fn named(self, size: int32) -> string:
        return `{size} of {self.total}`

    pub fn add(self, size: int64, by: Option[Named] = None) -> string:
        self.total += size
        return `{self.total}{by is None ? '-' : '+'}`

    pub fn same(self, other: Sum) -> bool:
        return self.total == other.total

class Double(Sum):
    pub override fn add(self, size: int64, by: Option[Named] = None) -> string:
        self.total += size * 2
        return `{self.total}`

class Holder[T: Adder]:
    pub item: T

    fn new(item: T):
        self.item = item

    pub fn made(self) -> T:
        print('made')
        return self.item

    pub fn go(self) -> None:
        print(self.item.add(any(1, 2)))
        print(self.made().add(any(1, 2)))

fn named[T: Named](a: T) -> None:
    print(a.named(any(1, 2)))

fn go[T: Adder](a: T, b: T) -> None:
    print(a.add(any(1, 2)))
    print(a.add(1, any(a, b)))
    print(a.add(all(any(1, 2), 3)))
    print(a.same(any(a, b)))
    print(any(1, 2) |> a.add)
    let some: Option[T] = a
    print(some?.add(any(1, 2)))
    print(a.name())

fn main() -> None:
    go(Sum(), Sum())
    go(Double(), Double())
    let value: Named = Sum()
    named(value)
    Holder(Double()).go()
"""


def test_super_calls_the_method_of_the_base_for_each_member(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        SUPER,
        "any('a-', 'b-')\nall('ax', 'ay')\nany(any('a-', 'b-'), 'b-')\nany('a-', 'b-')\n"
        "[a, b, a, a, a, b, b, a, b]\nany('a/3', 'b/3')\nany('t!5', 'u!5')\nany('t!5', 't!6')\nany(1, 2)\n"
        "any('a+', 'b+')\n",
    )


def test_super_follows_the_order_of_several_bases(tmp_path: Path) -> None:
    source = """class Root:
    pub fn who(self, n: int32) -> string:
        return `root {n}`

class Left(Root):
    pub override fn who(self, n: int32) -> string:
        print(super.who(any(n, n + 1)))
        return `left {n}`

class Right(Root):
    pub override fn who(self, n: int32) -> string:
        return `right {n}`

class Both(Left, Right):
    pub fn go(self) -> None:
        print(super.who(all(10, 20)))

fn main() -> None:
    Left().who(1)
    Both().go()
"""
    run_with_asan(
        tmp_path,
        source,
        "any('root 1', 'root 2')\nany('right 10', 'right 11')\nany('right 20', 'right 21')\nall('left 10', 'left 20')\n",
    )


def test_a_bound_calls_the_method_of_the_type_argument_for_each_member(tmp_path: Path) -> None:
    summed = (
        "any('1-', '3-')\nany('4+', '5+')\nall(any('6-', '8-'), '11-')\nany(true, false)\n"
        "any('12-', '14-')\nany('15-', '17-')\nsum 17\n"
    )
    doubled = (
        "any('2', '6')\nany('8', '10')\nall(any('12', '16'), '22')\nany(true, false)\n"
        "any('24', '28')\nany('30', '34')\nsum 34\n"
    )
    run_with_asan(tmp_path, BOUND, f"{summed}{doubled}any('1 of 0', '2 of 0')\nany('2', '6')\nmade\nany('8', '12')\n")


def test_a_bound_calls_the_methods_that_other_types_have_from_the_start(tmp_path: Path) -> None:
    source = """record Point:
    x: int32

fn equal[T: Equatable](a: T, b: T) -> None:
    print(a.equals(any(a, b)))

fn order[T: Comparable](a: T, b: T) -> None:
    print(a.compare(any(a, b)))

fn main() -> None:
    equal(1, 2)
    equal(`a{1}`, 'b')
    equal(Point {x: 1}, Point {x: 2})
    equal([`a{1}`], ['b'])
    order(1, 2)
    order('b', 'a')
"""
    run_with_asan(tmp_path, source, "any(true, false)\n" * 4 + "any(0, -1)\nany(0, 1)\n")


def test_an_async_function_and_one_with_effects_call_for_each_member(tmp_path: Path) -> None:
    source = """effect Ask:
    fn ask() -> int32:
        ...

protocol Adder:
    fn add(self, size: int32) -> int32

class Sum:
    pub total: int32 = 0

    pub fn add(self, size: int32) -> int32:
        self.total += size
        return self.total

class Child(Sum):
    pub override fn add(self, size: int32) -> int32:
        return -1

    pub fn asks(self) -> int32 & {Ask}:
        print(super.add(any(perform Ask.ask(), 5)))
        return self.total + perform Ask.ask()

    pub async fn later(self) -> int32:
        print(super.add(any(1, 2)))
        return self.total

fn asks[T: Adder](a: T) -> int32 & {Ask}:
    print(a.add(any(perform Ask.ask(), 5)))
    return perform Ask.ask()

async fn main() -> None:
    let first = handle Child().asks():
        effect Ask.ask() => resume 10
    print(first)
    let second = handle asks(Sum()):
        effect Ask.ask() => resume 10
    print(second)
    print(await Child().later())
"""
    run_with_asan(tmp_path, source, "any(10, 15)\n25\nany(10, 15)\n10\nany(1, 3)\n3\n")
