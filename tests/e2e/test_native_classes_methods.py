from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_executes_inherited_override_and_super(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    value: int32 = 40

    fn current() -> int32:
        return self.value

class Child(Base):
    override fn current() -> int32:
        return super.current() + 2

fn main() -> int32:
    let child: Child = Child()
    return child.current()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_dispatches_protocol_method_and_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Sized:
    length: int32
    fn value(self) -> int32:
        ...

class Box:
    length: int32 = 41

    fn value(self) -> int32:
        return self.length + 1

fn read(value: Sized) -> int32:
    return value.value() + value.length

fn main() -> int32:
    return read(Box())
""",
    )

    assert result.returncode == 83, result.stderr


def test_native_compiler_dispatches_inherited_protocol_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Sized:
    fn value(self) -> int32:
        ...

class Base:
    fn value(self) -> int32:
        return 41

class Child(Base):
    marker: int32 = 0
fn read(value: Sized) -> int32:
    return value.value()

fn main() -> int32:
    return read(Child())
""",
    )

    assert result.returncode == 41, result.stderr


def test_native_compiler_dispatches_inherited_protocol_method_with_multiple_bases(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Sized:
    fn value(self) -> int32:
        ...

class Left:
    left: int32 = 40

    fn value(self) -> int32:
        return self.left

class Base:
    padding: int32 = 7

class Child(Left, Base):
    marker: int32 = 0
fn read(value: Sized) -> int32:
    return value.value()

fn main() -> int32:
    return read(Child())
""",
    )

    assert result.returncode == 40, result.stderr


def test_native_compiler_dispatches_protocol_self_argument(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Comparable:
    fn compare(self, other: Self) -> int32:
        ...

class Box:
    fn compare(self, other: Self) -> int32:
        return 42

fn read(value: Comparable) -> int32:
    return value.compare(value)

fn main() -> int32:
    return read(Box())
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_dispatches_nested_protocol_field_access(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Inner:
    value: int32

protocol Outer:
    child: Inner

class Leaf:
    value: int32 = 42

class Box:
    child: Inner

    fn new(child: Inner):
        self.child = child

fn read(value: Outer) -> int32:
    return value.child.value

fn main() -> int32:
    return read(Box(Leaf()))
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_dispatches_inherited_protocol_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Sized:
    value: int32

class Base:
    value: int32 = 42

class Child(Base):
    marker: int32 = 0
fn read(value: Sized) -> int32:
    return value.value

fn main() -> int32:
    return read(Child())
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_dispatches_structural_associated_protocols(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Producer:
    type Item
    fn get(self) -> Item:
        ...

class Box:
    fn get(self) -> int32:
        return 41

fn read(value: Producer[Item=int32]) -> int32:
    return value.get()

fn main() -> int32:
    return read(Box())
""",
    )

    assert result.returncode == 41, result.stderr


def test_native_compiler_reboxes_protocol_self_return(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Cloneable:
    fn clone(self) -> Self:
        ...
    value: int32

class Box:
    value: int32 = 42

    fn clone(self) -> Box:
        return self

fn main() -> int32:
    let value: Cloneable = Box()
    let copy: Cloneable = value.clone()
    return copy.value
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_reboxes_protocol_option_self_return(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Cloneable:
    fn clone(self) -> Option[Self]:
        ...

class Box:
    fn clone(self) -> Option[Box]:
        return self

fn main() -> int32:
    let value: Cloneable = Box()
    let copy: Option[Cloneable] = value.clone()
    return 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_owns_managed_protocol_field_replacement(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Buffer:
    values: list[int32]

class Box:
    values: list[int32]

    fn new(values: list[int32]):
        self.values = values

fn replace(value: Buffer) -> int32:
    value.values := [42]
    return value.values.get(0)

fn main() -> int32:
    return replace(Box([1]))
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_preserves_managed_protocol_field_argument(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Buffer:
    values: list[int32]

class Box:
    values: list[int32]

    fn new(values: list[int32]):
        self.values = values

fn first(values: list[int32]) -> int32:
    return values.get(0)

fn read(value: Buffer) -> int32:
    return first(value.values)

fn main() -> int32:
    return read(Box([42]))
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_concrete_value_as_protocol(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Sized:
    fn value(self) -> int32:
        ...

class Box:
    fn value(self) -> int32:
        return 42

fn make() -> Sized:
    return Box()

fn main() -> int32:
    let value: Sized = make()
    return value.value()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_updates_protocol_field_with_compound_assignment(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Counter:
    value: int32

class Box:
    value: int32 = 1

fn increment(counter: Counter) -> int32:
    counter.value += 1
    return counter.value

fn main() -> int32:
    return increment(Box())
""",
    )

    assert result.returncode == 2, result.stderr


def test_native_compiler_dispatches_associated_option_return(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Producer:
    type Item
    fn get(self) -> Option[Item]:
        ...

class Box:
    fn get(self) -> Option[int32]:
        return 41

fn read(value: Producer[Item=int32]) -> int32:
    let result: Option[int32] = value.get()
    result += 0
    return 41

fn main() -> int32:
    return read(Box())
""",
    )

    assert result.returncode == 41, result.stderr


def test_native_compiler_dispatches_distinct_generic_protocol_specializations(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Producer:
    type Item
    fn get(self) -> Item:
        ...

class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

    fn get(self) -> T:
        return self.value

fn read_int(value: Producer[Item=int32]) -> int32:
    return value.get()

fn read_string(value: Producer[Item=string]) -> int32:
    let text: string = value.get()
    return int32(len(text))

fn main() -> int32:
    let number: Box[int32] = Box[int32](41)
    let text: Box[string] = Box[string]('ok')
    return read_int(number) + read_string(text) - 41
""",
    )

    assert result.returncode == 2, result.stderr


def test_native_compiler_dispatches_structural_generic_protocol_specialization(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """protocol Producer:
    type Item
    fn get(self) -> Item:
        ...

class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

    fn get(self) -> T:
        return self.value

fn read(value: Producer[Item=int32]) -> int32:
    return value.get()

fn read_string(value: Producer[Item=string]) -> int32:
    return int32(len(value.get()))

fn main() -> int32:
    return read(Box[int32](41)) + read_string(Box[string]('ok')) - 41
""",
    )

    assert result.returncode == 2, result.stderr


def test_native_compiler_executes_static_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Math:
    static fn answer() -> int32:
        return 42

fn main() -> int32:
    return Math.answer()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_managed_value_from_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Factory:
    fn values() -> list[int32]:
        let result: list[int32] = [42]
        return result

fn main() -> int32:
    let factory: Factory = Factory()
    let values: list[int32] = factory.values()
    return values.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_callable_class_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn increment(value: int32) -> int32:
    return value + 1

class Factory:
    operation: Callable[int32, int32] = increment

    fn get() -> Callable[int32, int32]:
        return self.operation

fn main() -> int32:
    let factory: Factory = Factory()
    let operation: Callable[int32, int32] = factory.get()
    return operation(41)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_rejects_lambda_capturing_class_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: int32 = 41

    fn operation() -> Callable[int32]:
        return lambda => self.value

fn main() -> int32:
    let box: Box = Box()
    let operation: Callable[int32] = box.operation()
    return operation()
""",
    )

    assert result.returncode == 1
    assert "uncollectable cycle" in result.stderr


def test_native_compiler_rejects_lambda_capturing_receiver_alias(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: int32 = 41

    fn operation() -> Callable[int32]:
        let alias: Box = self
        return lambda => alias.value

fn main() -> int32:
    let box: Box = Box()
    let operation: Callable[int32] = box.operation()
    return operation()
""",
    )

    assert result.returncode == 1
    assert "uncollectable cycle" in result.stderr


def test_native_compiler_retains_self_return_from_non_constructor_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Value:
    value: int32 = 42

    fn same() -> Value:
        return self

fn main() -> int32:
    let value: Value = Value()
    let same: Value = value.same()
    return same.value
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_owns_managed_static_method_parameter(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Reader:
    static fn first(values: list[int32]) -> int32:
        return values.get(0)

fn main() -> int32:
    return Reader.first([42])
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_parameterized_inherited_method_and_constructor(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base[T]:
    value: T

    fn new(value: T):
        self.value = value

    fn get() -> T:
        return self.value

class Child[U](Base[U]):
    fn new(value: U):
        super(value)

fn main() -> int32:
    let child: Child[int32] = Child[int32](42)
    return child.get()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_dispatches_protocol_on_literal_of_different_classes(tmp_path: Path) -> None:
    # docs/examples/03-advanced/16-protocols.sl
    run_with_asan(
        tmp_path,
        """protocol Display:
    fn display(self) -> string:
        ...

class Box:
    v: int32
    fn new(v: int32):
        self.v = v
    fn display(self) -> string:
        return `box {self.v}`

class Tag:
    name: string
    fn new(name: string):
        self.name = name
    fn display(self) -> string:
        return `#{self.name}`

fn show(items: list[Display]) -> None:
    for item in items:
        print(item.display())

fn build() -> list[Display]:
    return [Tag('r'), Box(7)]

fn main() -> None:
    let c: list[Display] = [Box(1), Tag('z')]
    show(c)
    show([Tag('a'), Box(2), Tag('b')])
    show(build())
    let m: map[string, Display] = {'b': Box(3), 't': Tag('m')}
    for value in m.values():
        print(value.display())
    let s: set[Display] = {Box(5), Tag('s')}
    print(len(s))
    let a: array[Display, 2] = ![Box(4), Tag('q')]
    for item in a:
        print(item.display())
""",
        "box 1\n#z\n#a\nbox 2\n#b\n#r\nbox 7\nbox 3\n#m\n2\nbox 4\n#q\n",
    )


def test_lambda_captures_values_taken_from_the_receiver(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/11-classes.sl
    run_with_asan(
        tmp_path,
        """class Step:
    pub size: int32

    fn new(size: int32):
        self.size = size

    fn apply(self, value: int32) -> int32:
        return value + self.size

class Counter:
    base: int32
    label: string
    seen: list[string]
    step: Step

    fn new(base: int32, label: string, seen: list[string], step: Step):
        self.base = base
        self.label = label
        self.seen = seen
        self.step = step

    fn twice(self) -> int32:
        return self.base * 2

    fn shower(self) -> Callable[int32, string]:
        let start = self.base
        let total = self.twice()
        let label = self.label
        let seen = self.seen
        let step = self.step
        return lambda value: int32 -> string => `{label} {len(seen)} {step.apply(value) + start + total}`

fn make(base: int32) -> Callable[int32, string]:
    let counter = Counter(base, `from {base}`, [`seen {base}`], Step(100))
    return counter.shower()

fn main() -> None:
    let show = make(1)
    print(show(10))
    print(show(20))
""",
        "from 1 1 113\nfrom 1 1 123\n",
    )


def test_self_names_the_class_before_a_static_member(tmp_path: Path) -> None:
    source = """class A:
    pub n: int32 = 1
    pub static LIMIT: int32 = 7
    pub static fn default() -> Self:
        return A()
    pub static fn two() -> tuple[int32, int32]:
        return (Self.default().n, Self.LIMIT)
    pub fn other(self) -> Self:
        return Self.default()
class B(A):
    pub m: int32 = 2
    pub static fn three() -> int32:
        return Self.default().n + Self.LIMIT
class Box[T: Default]:
    pub v: T
    pub fn new(v: T):
        self.v = v
    pub static fn make() -> Box[T]:
        return Box[T](T.default())
    pub static fn again() -> Box[T]:
        return Self.make()
    pub fn next(self) -> Self:
        let f = lambda => Self.make().v
        print(f())
        return Self.make()
    pub static fn of[U: Default]() -> U:
        return U.default()
    pub fn u(self) -> int32:
        return Self.of[int32]()
fn main() -> None:
    let a = A.two()
    print(a)
    print(A().other().n)
    print(B.three())
    print(Box[string].again().v == '')
    print(Box[int32].make().next().v)
    print(Box[int32](4).u())
"""
    run_with_asan(tmp_path, source, "(1, 7)\n1\n8\ntrue\n0\n0\n0\n")
