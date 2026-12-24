"""A call for each member of a junction runs on the object itself, so what it writes stays."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

DOOR = """class Door:
    pub opened: int32 = 0
    pub last: int32 = 0
    pub names: list[string] = []

    pub fn open(self, port: int32) -> bool:
        self.opened += 1
        self.last := self.last * 10 + port
        self.names.append(`p{port}`)
        return port == 2

    pub fn both(self, a: int32, b: int32 = 7) -> int32:
        self.last := self.last * 10 + a * b
        return self.last

    pub fn show(self) -> None:
        print(`{self.opened} {self.last} {self.names}`)

"""


# docs/examples/03-advanced/18-junctions.sl: a method call distributes over a junction argument.
@pytest.mark.parametrize(
    ("setup", "call"),
    [
        ("", "d.open(any(1, 2))"),
        ("", "open(d, any(1, 2))"),
        ("", "d.open(port=any(1, 2))"),
        ("", "any(1, 2) |> d.open"),
        ("let o: Option[Door] = d", "o?.open(any(1, 2))"),
        ("let h = Holder(d)", "h.door.open(any(1, 2))"),
        ("let h = Holder(d)", "h.run()"),
        ("let o: Opens = d", "o.open(any(1, 2))"),
        ("fn inner() -> any[bool]:\n        return d.open(any(1, 2))", "inner()"),
    ],
)
def test_the_method_form_writes_what_the_function_form_does(tmp_path: Path, setup: str, call: str) -> None:
    source = f"""{DOOR}protocol Opens:
    fn open(self, port: int32) -> bool

class Holder:
    pub door: Door

    fn new(door: Door):
        self.door = door

    pub fn run(self) -> any[bool]:
        return self.door.open(any(1, 2))

fn open(door: Door, port: int32) -> bool:
    return door.open(port)

fn main() -> None:
    let d = Door()
    {setup}
    print({call})
    d.show()
"""
    run_with_asan(tmp_path, source, "any(false, true)\n2 12 [p1, p2]\n")


def test_the_receiver_and_the_arguments_run_once(tmp_path: Path) -> None:
    source = f"""{DOOR}fn traced(d: Door) -> Door:
    print('receiver')
    return d

fn number(value: int32) -> int32:
    print(`number {{value}}`)
    return value

let shared = Door()

fn main() -> None:
    let d = Door()
    print(traced(d).both(any(number(1), 2), number(3)))
    print(d.both(b=any(1, 2), a=number(1)))
    print(d.both(any(0, all(1, 0))))
    d.last := 0
    print(d.both(any(1, 2), all(1, 2)))
    d.show()
    let first = d
    print(d.open(any((d := Door()).last, 2)))
    first.show()
    d.show()
    print(shared.open(all(1, 2)))
    shared.show()
"""
    run_with_asan(
        tmp_path,
        source,
        "receiver\nnumber 1\nnumber 3\nany(3, 36)\nnumber 1\nany(361, 3612)\n"
        "any(36120, all(361207, 3612070))\nany(1, 12, 122, 1224)\n0 1224 []\n"
        "any(false, true)\n2 122402 [p0, p2]\n0 0 []\nall(false, true)\n2 12 [p1, p2]\n",
    )


def test_inherited_and_generic_methods_write_to_the_object(tmp_path: Path) -> None:
    source = """class Base:
    pub n: int32 = 0

    pub fn add(self, x: int32) -> int32:
        self.n := self.n * 10 + x
        return self.n

class Same(Base):
    pub other: string = 'x'

class Child(Base):
    pub override fn add(self, x: int32) -> int32:
        self.n += 100
        return super.add(x)

class Box[T]:
    pub value: T

    fn new(value: T) -> Self:
        self.value = value
        return self

    pub fn swap(self, value: T) -> T:
        let old = self.value
        self.value := value
        return old

fn main() -> None:
    let same = Same()
    print(same.add(any(1, 2)))
    print(same.n)
    let child: Base = Child()
    print(child.add(any(1, 2)))
    print(child.n)
    let box = Box[string]('a')
    print(box.swap(any('b', 'c')))
    print(box.value)
"""
    run_with_asan(tmp_path, source, "any(1, 12)\n12\nany(1001, 11012)\n11012\nany('a', 'b')\nc\n")


def test_an_operator_uses_the_object_itself(tmp_path: Path) -> None:
    source = """class Account:
    pub total: int32
    pub next: Option[Account] = None

    fn new(total: int32):
        self.total = total

    pub fn add(self, other: Account) -> Account:
        self.total += other.total
        return Account(self.total)

    pub fn compare(self, other: Account) -> int32:
        self.total += 100
        return self.total - other.total

    pub fn equals(self, other: Account) -> bool:
        self.total += 1000
        return self.total == other.total

    pub fn note(self, other: Account) -> int32:
        other.total += 1
        return other.total

fn main() -> None:
    let a = Account(0)
    # An object that holds itself has no copy.
    a.next := a
    let sums = a + any(Account(1), Account(2))
    print(sums.total)
    print(a < any(Account(1), Account(300)))
    print(any(Account(1203), Account(2)) == a)
    print(a.total)
    let first = any(Account(0), Account(0))
    let second = all(Account(0), Account(0))
    print(first.note(second))
    print(second.total)
    a.next := None
"""
    run_with_asan(
        tmp_path,
        source,
        "any(1, 3)\nany(false, true)\nany(false, false)\n203\nany(all(1, 1), all(2, 2))\nall(2, 2)\n",
    )
