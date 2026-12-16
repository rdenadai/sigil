"""Constructor spread coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_constructor_distributes_junction_from_spread(tmp_path):
    run_asan(
        tmp_path,
        """class Box:
    pub value: int32
    fn new(value: int32):
        self.value = value
fn main() -> None:
    let values = (any(1, 2),)
    let boxes = Box(...values)
    print(boxes.value)
""",
        "any(1, 2)\n",
    )


def test_implicit_constructor_evaluates_empty_spreads(tmp_path):
    run_asan(
        tmp_path,
        """class Box:
    pub value: int32 = 42
fn empty(value: int32) -> tuple[]:
    print(value)
    return ()
fn main() -> None:
    let box = Box(...empty(1), ...empty(2))
    print(box.value)
""",
        "1\n2\n42\n",
    )


def test_super_evaluates_spread_before_parent_constructor(tmp_path):
    run_asan(
        tmp_path,
        """class Parent:
    pub value: int32
    fn new(value: int32):
        self.value = value
class Child(Parent):
    pub own: int32
    fn new(value: int32, own: int32):
        super(...empty(), ...(value,))
        self.own = own
fn empty() -> tuple[]:
    print(1)
    return ()
fn main() -> None:
    let child = Child(40, 2)
    print(child.value + child.own)
""",
        "1\n42\n",
    )


def test_imported_implicit_constructor_evaluates_empty_spread(tmp_path):
    (tmp_path / "helpers.sl").write_text("""export class Box:
    pub value: int32 = 42
""")
    run_asan(
        tmp_path,
        """import helpers
fn empty() -> tuple[]:
    print(1)
    return ()
fn main() -> None:
    let box = helpers.Box(...empty())
    print(box.value)
""",
        "1\n42\n",
    )
