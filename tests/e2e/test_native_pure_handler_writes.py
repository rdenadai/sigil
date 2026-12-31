"""Handling effects cannot conceal writes to a parameter or a handler result."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_effectful_callee_writes_through_a_resumed_list(tmp_path: Path) -> None:
    source = """effect Ask:
    fn items() -> list[int32]:
        ...
fn change() -> int32 & {Ask}:
    let xs = perform Ask.items()
    xs.append(1)
    return 1
pure fn work(ys: list[int32]) -> int32:
    return handle change():
        effect Ask.items() => resume ys
fn main() -> None:
    print(1)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0391" in result.stderr
    assert "changes a value that comes from a handler or a `perform`" in result.stderr


def test_an_abort_can_return_the_parameter_from_a_handled_call(tmp_path: Path) -> None:
    source = """effect Ask:
    fn choose() -> int32:
        ...
fn ask() -> list[int32] & {Ask}:
    perform Ask.choose()
    return []
pure fn change(xs: list[int32]) -> None:
    let ys: list[int32] = handle ask():
        effect Ask.choose():
            if xs.len() > 0:
                abort xs
            return resume 1
    ys.append(1)
fn main() -> None:
    print(1)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0391" in result.stderr
    assert "changes its parameter 'xs'" in result.stderr
