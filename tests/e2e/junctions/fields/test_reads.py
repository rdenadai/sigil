from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_reads_fields_from_nested_class_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    pub value: int32 = 0

    fn new(value: int32) -> Box:
        self.value := value
        return self

fn main() -> None:
    let nested: any[all[Box]] = any(all(Box(1), Box(2)))
    print(nested.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(1, 2))\n"


@E2E_SKIP
def test_native_compiler_reads_nested_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Inner:
    value: int32
    name: string

record Outer:
    inner: any[Inner]

fn main() -> None:
    let outers: any[Outer] = any(Outer { inner: any(Inner { value: 1, name: 'one' }, Inner { value: 2, name: 'two' }) }, Outer { inner: any(Inner { value: 3, name: 'three' }, Inner { value: 4, name: 'four' }) })
    print(outers.inner.value)
    print(outers.inner.name)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(any(1, 2), any(3, 4))\nany(any('one', 'two'), any('three', 'four'))\n"


@E2E_SKIP
def test_native_compiler_reads_field_after_nested_junction_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 7

class Box:
    pub fn make(self) -> Counter:
        return Counter()

fn main() -> None:
    let boxes: any[all[Box], Box] = any(all(Box(), Box()), Box())
    print(boxes.make().value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(7, 7), 7)\n"


@E2E_SKIP
def test_native_compiler_reads_scalar_field_after_chained_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Leaf:
    pub value: int32 = 7

class Inner:
    pub fn get(self) -> Leaf:
        return Leaf()

class Box:
    pub inner: Inner

    fn new(inner: Inner) -> Box:
        self.inner = inner
        return self

fn main() -> None:
    let box: Box = Box(Inner())
    print(box.inner.get().value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


@E2E_SKIP
def test_native_compiler_reads_fields_from_junction_receivers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    let values: any[int32] = counters.value
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_reads_record_fields_from_junction_receivers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Person:
    name: string

fn main() -> None:
    let people: any[Person] = any(Person { name: 'Ana' }, Person { name: 'Bia' })
    let names: any[string] = people.name
    print(names)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any('Ana', 'Bia')\n"


@E2E_SKIP
def test_native_compiler_keeps_managed_junction_field_results_alive(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Person:
    name: string

fn main() -> None:
    let names: any[string] = any()
    if true:
        let people: any[Person] = any(Person { name: 'Ana' }, Person { name: 'Bia' })
        names := people.name
    print(names)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any('Ana', 'Bia')\n"


@E2E_SKIP
def test_native_compiler_reads_generic_record_fields_from_junction_receivers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Box[T]:
    value: T

fn main() -> None:
    let boxes: any[Box[int32]] = any(Box { value: 1 }, Box { value: 2 })
    let values: any[int32] = boxes.value
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_reads_nested_record_fields_from_junction_receivers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """record Address:
    city: string

record Person:
    address: Address

fn main() -> None:
    let people: any[Person] = any(Person { address: Address { city: 'Oslo' } }, Person { address: Address { city: 'Lima' } })
    let cities: any[string] = people.address.city
    print(cities)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any('Oslo', 'Lima')\n"
