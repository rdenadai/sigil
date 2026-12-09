"""List spreads for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_list_spread_evaluates_in_order_and_copies_managed_elements(tmp_path):
    run_asan(
        tmp_path,
        """fn make() -> list[string]:
    print(1)
    return [`first {2}`, `second {3}`]
fn last() -> string:
    print(4)
    return `last {5}`
fn main() -> None:
    let source = make()
    let combined = [...source, last(), ...make()]
    source.append(`later {6}`)
    print(combined)
    print(source)
""",
        "1\n4\n1\n[first 2, second 3, last 5, first 2, second 3]\n[first 2, second 3, later 6]\n",
    )


def test_list_spread_supports_empty_bool_and_nested_lists(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let flags: list[bool] = []
    let combined = [true, ...flags, false]
    print(combined)
    let inner = [1, 2]
    let outer = [inner]
    let copied = [...outer]
    match copied:
        [head] => print(head)
        _ => print(0)
    match outer:
        [head] => print(head)
        _ => print(0)
""",
        "[true, false]\n[1, 2]\n[1, 2]\n",
    )


def test_list_spread_copies_before_later_side_effects(tmp_path):
    run_asan(
        tmp_path,
        """fn mutate(values: list[int32]) -> int32:
    values.append(3)
    return 9
fn main() -> None:
    let source = [1, 2]
    let result = [...source, mutate(source), ...source]
    print(result)
""",
        "[1, 2, 9, 1, 2, 3]\n",
    )


def test_list_spread_from_temporary_record_field(tmp_path):
    run_asan(
        tmp_path,
        """record Holder:
    items: list[string]
fn make() -> Holder:
    return Holder { items: [`item {1}`] }
fn main() -> None:
    let result = [...make().items]
    print(result)
""",
        "[item 1]\n",
    )
