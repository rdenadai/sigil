"""Purity follows callback effects, including lazy uses of aliases."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_pure_iterator_stages_write_only_the_fresh_output(tmp_path: Path) -> None:
    source = """pure fn squares(values: list[int32]) -> Result[list[int32], PipelineError]:
    let out: list[int32] = []
    for value in iter(values) |> filter(lambda n => n % 2 == 0) |> transform(lambda n => n * n):
        out.append(value)
    return Ok(out)
fn main() -> None:
    match squares([1, 2, 3, 4]):
        Ok(values) => print(values)
        Err(_) => print(0)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "[4, 16]\n"


def test_lazy_transform_sees_the_replacement_before_consumption(tmp_path: Path) -> None:
    source = """class Box:
    pub items: list[int32] = []
fn append_item(box: Box) -> int32:
    box.items.append(1)
    return 1
pure fn run(values: list[int32]) -> Result[int32, PipelineError]:
    let box = Box()
    let stream = iter([box]) |> transform(append_item)
    box.items := values
    return Ok((try next(stream)) ?? 0)
fn main() -> None:
    print(1)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0391" in result.stderr
    assert "changes its parameter 'values'" in result.stderr
