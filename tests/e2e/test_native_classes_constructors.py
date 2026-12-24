from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_compiler_evaluates_omitted_parameter_default(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32 = 1) -> int32:
    return left + right

fn main() -> int32:
    return add(41)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_evaluates_default_from_previous_parameter(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32 = left + 1) -> int32:
    return left + right

fn main() -> int32:
    return add(40)
""",
    )

    assert result.returncode == 81, result.stderr


def test_native_compiler_default_uses_bound_parameter_not_caller_local(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn add(left: int32, right: int32 = left + 1) -> int32:
    return left + right

fn main() -> int32:
    let left: int32 = 100
    return add(40)
""",
    )

    assert result.returncode == 81, result.stderr


def test_native_compiler_method_default_can_use_self(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: int32

    fn new(value: int32):
        self.value = value

    fn read(offset: int32 = self.value) -> int32:
        return offset

fn main() -> int32:
    let box: Box = Box(42)
    return box.read()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_specializes_typed_callable_default_in_generic_class(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box[T]:
    operation: Callable[T, T] = lambda value: T -> T => value

    fn get() -> Callable[T, T]:
        return self.operation

fn main() -> int32:
    let box: Box[int32] = Box[int32]()
    let operation: Callable[int32, int32] = box.get()
    return operation(41)
""",
    )

    assert result.returncode == 41, result.stderr


def test_native_compiler_initializes_parent_without_constructor(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Parent:
    value: int32 = 0

class Child(Parent):
    own: int32

    fn new(own: int32):
        self.value := 40
        self.own = own

fn main() -> int32:
    let child: Child = Child(2)
    return child.value + child.own
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_named_constructor_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Pair:
    left: int32
    right: int32

    fn new(left: int32, right: int32):
        self.left = left
        self.right = right

fn main() -> int32:
    let pair: Pair = Pair(right=2, left=40)
    return pair.left + pair.right
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_constructor_super_once(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Parent:
    value: int32

    fn new(value: int32):
        self.value = value

class Child(Parent):
    own: int32

    fn new(value: int32, own: int32):
        super(value)
        self.own = own

fn main() -> int32:
    let child: Child = Child(40, 2)
    return child.value + child.own
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_initializes_multiple_bases_from_named_super_pool(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class A:
    a: int32

    fn new(a: int32):
        self.a = a

class B:
    b: int32

    fn new(b: int32):
        self.b = b

class C(A, B):
    c: int32

    fn new(a: int32, b: int32, c: int32):
        super(a=a, b=b)
        self.c = c

fn main() -> int32:
    let value: C = C(1, 2, 39)
    return value.a + value.b + value.c
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_preserves_named_pool_through_nested_super(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class A:
    a: int32

    fn new(a: int32):
        self.a = a

class B(A):
    b: int32

    fn new(a: int32, b: int32):
        super(a)
        self.b = b

class C(B):
    c: int32

    fn new(a: int32, b: int32, c: int32):
        super(a=a, b=b)
        self.c = c

fn main() -> int32:
    let value: C = C(1, 2, 39)
    return value.a + value.b + value.c
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_initializes_multiple_inheritance_using_concrete_layout(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class A:
    a: int32 = 0

    fn new(a: int32):
        self.a := a

class B:
    b: int32 = 0

    fn new(b: int32):
        self.b := b

class C(A, B):
    c: int32 = 0

    fn new(a: int32, b: int32, c: int32):
        super(a=a, b=b)
        self.c := c

fn main() -> int32:
    let value: C = C(1, 2, 39)
    return value.a * 10 + value.b + value.c
""",
    )

    assert result.returncode == 51, result.stderr


def test_native_compiler_runs_each_multiple_inheritance_constructor_body_once(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class A:
    a: int32 = 0

    fn new():
        self.a := 1

class B:
    b: int32 = 0

    fn new():
        self.b := 10

class C(A, B):
    c: int32 = 0

    fn new():
        super()
        self.c := 100

fn main() -> int32:
    let value: C = C()
    return value.a + value.b + value.c
""",
    )

    assert result.returncode == 111, result.stderr


def test_native_compiler_stops_inlined_constructor_after_return(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    value: int32

    fn new(value: int32):
        self.value = value
        return
        self.value := 99

class Child(Base):
    own: int32

    fn new(value: int32, own: int32):
        super(value)
        self.own = own

fn main() -> int32:
    let child: Child = Child(7, 35)
    return child.value
""",
    )

    assert result.returncode == 7, result.stderr


def test_native_compiler_follows_c3_for_cooperative_super_methods(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Root:
    fn value() -> int32:
        return 1

class Left(Root):
    override fn value() -> int32:
        return super.value() + 10

class Right(Root):
    override fn value() -> int32:
        return super.value() + 100

class Child(Left, Right):
    marker: int32 = 0

    fn new(marker: int32 = 0):
        self.marker := marker

    override fn value() -> int32:
        return super.value()

fn main() -> int32:
    let child: Child = Child()
    return child.value()
""",
    )

    assert result.returncode == 111, f"status={result.returncode} stderr={result.stderr}"


def test_native_compiler_uses_next_c3_method_implementation(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Root:
    fn value() -> int32:
        return 1

class Left(Root):
    fn marker() -> int32:
        return 0

class Right(Root):
    override fn value() -> int32:
        return super.value() + 10

class Child(Left, Right):
    override fn value() -> int32:
        return super.value()

fn main() -> int32:
    let child: Child = Child()
    return child.value()
""",
    )

    assert result.returncode == 11, result.stderr


def test_native_compiler_runs_diamond_constructor_chain_once(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Root:
    fn describe(self) -> int32:
        return 1

class Left(Root):
    left: int32

    fn new(left: int32):
        self.left = left

    override fn describe(self) -> int32:
        return super.describe() + 10

class Right(Root):
    right: int32

    fn new(right: int32):
        self.right = right

    override fn describe(self) -> int32:
        return super.describe() + 100

class Diamond(Left, Right):
    label: int32

    fn new(left: int32, right: int32, label: int32 = 1):
        super(right=right, left=left)
        self.label = label

    override fn describe(self) -> int32:
        return super.describe() + self.label

fn main() -> int32:
    let value: Diamond = Diamond(label=1, right=2, left=1)
    return value.describe()
""",
    )

    assert result.returncode == 112, result.stderr


COLLECTION_FIELD_DEFAULTS = """class Bag:
    count: int32 = 0
    items: list[int32] = []
    names: list[string] = ['a']

    fn new(count: int32) -> Bag:
        self.count := count
        self.items.append(count)
        return self

    fn size() -> int64:
        return self.items.len() + self.names.len()

class Shelf:
    items: list[int32] = []
    tags: set[string] = {'x'}
    rest: list[int32] = []

    fn new(rest: list[int32] = [9]) -> Shelf:
        self.rest := rest
        return self

    fn size() -> int64:
        return self.items.len() + self.tags.len()

fn main() -> None:
    let bag: Bag = Bag(5)
    print(bag.size())
    print(bag.items.get(0))
    let shelf: Shelf = Shelf()
    print(shelf.size())
"""


def test_native_compiler_keeps_collection_field_defaults(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/11-classes.sl: fields with a default need no constructor assignment.
    run_with_asan(tmp_path, COLLECTION_FIELD_DEFAULTS, "2\n5\n1\n")


def test_a_constructor_calls_methods_that_use_only_fields_with_a_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Base:
    pub names: list[string] = []
    pub kind: string
    fn new(kind: string):
        self.add('first')
        self.kind = kind
        self.hook()
    pub fn add(self, name: string) -> None:
        self.names.append(name)
    pub fn hook(self) -> None:
        self.add(self.kind)
class Derived(Base):
    pub note: Option[string]
    pub extra: list[string] = ['x']
    pub last: string
    fn new(kind: string, last: string):
        super(kind)
        self.add('second')
        self.last = last
        self.show()
    pub override fn hook(self) -> None:
        self.add(self.extra.get(0))
        self.add(self.note ?? 'none')
        super.hook()
    pub fn show(self) -> None:
        print(`{self.names} {self.last}`)

fn main() -> None:
    let derived = Derived('kind', 'last')
""",
        "[first, x, none, kind, second] last\n",
    )
