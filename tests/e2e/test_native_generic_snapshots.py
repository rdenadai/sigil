"""Generic snapshots must be checked at the outer call that supplies a concrete type."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

_CLASSES = """\
class Node:
    pub kids: list[Node] = []
class Leaf:
    pub value: int32 = 1
"""


@pytest.mark.parametrize(
    ("expression", "given", "diagnostic"),
    [
        ("(1, [value])", "Node()", "Recursive class field involving 'Node'"),
        ("Row { field: [value] }", "Leaf()", "Record field cannot store 'Leaf'"),
        ("(1, [value])", "Leaf()", ""),
        ("Row { field: [value] }", "2", ""),
    ],
)
def test_nested_specialization_rechecks_stored_fields(
    tmp_path: Path, expression: str, given: str, diagnostic: str
) -> None:
    source = (
        _CLASSES
        + f"""\
record Row[T]:
    field: T

fn inner[U](value: U) -> int32:
    let snapshot = {expression}
    return 7

fn outer[T](value: T) -> int32:
    return inner(value)

fn main() -> None:
    print(outer({given}))
"""
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    if diagnostic:
        assert result.returncode != 0
        assert diagnostic in result.stderr
        assert "program.sl:16:11" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "7\n"


def test_unpacking_a_tuple_literal_does_not_snapshot_its_elements(tmp_path: Path) -> None:
    source = (
        _CLASSES
        + """\
fn first[T](left: T, right: T) -> T:
    let (item, _) = (left, right)
    return item

fn main() -> None:
    print(first(Node(), Node()).kids.len())
"""
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n"
