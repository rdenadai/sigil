"""Purity must account for writes on paths where a comparison or task can defer them."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_assignment_in_a_comparison_suffix_can_be_skipped(tmp_path: Path) -> None:
    source = """fn update(a: int64) -> int64:
    let values = [1]
    let _ = 1 < a < (values := []).len()
    return values.len()
fn main() -> None:
    print(update(1))
    print(update(2))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n0\n"


def test_skipped_assignment_does_not_break_the_parameter_alias(tmp_path: Path) -> None:
    source = """pure fn change(xs: list[int32], a: int64) -> None:
    let ys = xs
    let _ = 1 < a < (ys := []).len()
    ys.append(1)
fn main() -> None:
    change([1], 1)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0391" in result.stderr
    assert "changes its parameter 'xs'" in result.stderr


def test_spawn_keeps_the_task_write_visible_to_the_caller(tmp_path: Path) -> None:
    source = """class Box:
    pub items: list[int32] = []
async fn later(b: Box) -> int32:
    b.items.append(1)
    return 1
async fn make() -> Box:
    let box = Box()
    let task = spawn(later(box))
    return box
pure async fn change(xs: list[int32]) -> int32:
    let box = await make()
    box.items := xs
    return 1
fn main() -> None:
    print(1)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0391" in result.stderr
    assert "changes its parameter 'xs'" in result.stderr
