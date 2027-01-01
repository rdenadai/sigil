"""A compound update replaces a present matrix and preserves previous aliases."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_an_optional_matrix_update_is_fresh_even_if_the_rhs_reassigns_the_slot(tmp_path: Path) -> None:
    source = """let saved: Option[Matrix[int32]] = m![2, 3]
fn replace() -> int32:
    saved := None
    return 2
pure fn change(x: Option[Matrix[int32]]) -> None:
    x += 1
    x?.set([0], 5)
fn main() -> None:
    saved *= replace()
    change(saved)
    print(saved)
"""
    run_with_asan(tmp_path, source, "[4, 6]\n")


def test_an_absent_matrix_uses_the_same_compound_assignment_trap_as_other_options(tmp_path: Path) -> None:
    source = """fn main() -> None:
    let x: Option[Matrix[int32]] = None
    x += 1
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "compound assignment to None" in result.stderr
