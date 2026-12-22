"""Native coverage for docs/examples/03-advanced/20-generics.sl."""

from __future__ import annotations

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("parameter", ["value: int32", "value: T"])
def test_none_function_may_omit_its_return(tmp_path, parameter):
    generic = "[T]" if parameter.endswith("T") else ""
    source = f"""fn show{generic}({parameter}, quiet: bool) -> None:
    let names: list[string] = [`name {{1}}`]
    if quiet:
        return
    print(value)

fn main() -> None:
    show(1, false)
    show(2, true)
"""
    run_with_asan(tmp_path, source, "1\n")


def test_generic_function_iterates_over_its_collections(tmp_path):
    source = """fn last[T](values: list[T], start: T) -> T:
    let found: T = start
    for value in values:
        found := value
    return found

fn show[T](unique: set[T], fixed: array[T, 2]) -> None:
    for index, value in unique:
        print(index)
        print(value)
    for value in fixed:
        print(value)

fn main() -> None:
    let numbers: list[int32] = [1, 2]
    let names: list[string] = ['a', `b{1}`]
    print(last(numbers, 0))
    print(last(names, ''))
    show({1}, ![2, 3])
    show({'x'}, !['y', 'z'])
"""
    run_with_asan(tmp_path, source, "2\nb1\n0\n1\n2\n3\n0\nx\ny\nz\n")


def test_generic_function_filters_its_iterator(tmp_path):
    source = """fn copy[T](values: list[T]) -> Result[list[T], PipelineError]:
    return iter(values) |> filter(lambda value: T -> bool => true) |> to_list()

fn main() -> None:
    let names: list[string] = ['a', 'b']
    match copy(names):
        Ok(values) => print(values)
        _ => print('failed')
"""
    run_with_asan(tmp_path, source, "[a, b]\n")


def test_generic_body_constructs_the_class_for_its_type_argument(tmp_path):
    run_with_asan(
        tmp_path,
        """class Counter[T]:
    pub count: int32 = 0
    pub items: list[T] = []

    fn add(self, item: T) -> None:
        self.items.append(item)
        self.count := self.count + 1

class Holder[T]:
    pub value: T

    fn new(value: T):
        self.value = value

fn make[T](x: T, y: T) -> int32:
    let c = Counter[T]()
    c.add(x)
    c.add(y)
    return c.count + int32(len(c.items))

fn wrap[T](x: T) -> Holder[T]:
    return Holder[T](x)

fn main() -> None:
    print(make(3, 4))
    print(make('a', `b{1}`))
    print(wrap(`h{2}`).value)
""",
        "4\n4\nh2\n",
    )


def test_generic_body_constructs_a_class_of_a_nested_generic(tmp_path):
    run_with_asan(
        tmp_path,
        """class Counter[T]:
    pub count: int32 = 0
    pub items: list[T] = []

    fn add(self, item: T) -> None:
        self.items.append(item)
        self.count := self.count + 1

class Pair[A, B]:
    pub a: A
    pub b: B

    fn new(a: A, b: B):
        self.a = a
        self.b = b

fn pr[T, U](x: T, y: U) -> int32:
    let p = Pair[U, T](y, x)
    let c = Counter[Pair[U, T]]()
    c.add(p)
    return c.count + int32(len(c.items))

fn main() -> None:
    print(pr(1, `a{2}`))
""",
        "2\n",
    )
