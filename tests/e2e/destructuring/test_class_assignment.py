"""Class assignment coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_class_assignment_writes_inherited_and_managed_fields(tmp_path):
    run_asan(
        tmp_path,
        """class Base:
    pub a: int32 = 1
class Marker(Base):
    pub value: int32 = 4
    pub name: string = 'marker'
fn main() -> None:
    let value = 0
    let a = 0
    let name = `old {1}`
    Marker { value, a, name } := Marker()
    print(value + a)
    print(name)
""",
        "5\nmarker\n",
    )


def test_class_assignment_reads_a_live_instance_once(tmp_path):
    run_asan(
        tmp_path,
        """class Box:
    pub label: string = 'box'
    pub items: list[int32]
    fn new(items: list[int32]) -> Box:
        self.items = items
        return self
fn make() -> Box:
    print('make')
    return Box([1, 2])
fn main() -> None:
    let kept = Box([1, 2])
    let label = ''
    let items: list[int32] = []
    (Box { label, items }, _) := (make(), 0)
    print(label)
    print(items)
    Box { items } := kept
    print(items)
    print(kept.label)
""",
        "make\nbox\n[1, 2]\n[1, 2]\nbox\n",
    )


def test_class_assignment_binds_generic_class_fields(tmp_path):
    run_asan(
        tmp_path,
        """class Holder[T]:
    pub item: T
    fn new(item: T) -> Holder[T]:
        self.item = item
        return self
fn main() -> None:
    let item = ''
    Holder { item } := Holder[string]('held')
    print(item)
""",
        "held\n",
    )
