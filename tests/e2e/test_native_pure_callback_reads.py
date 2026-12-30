"""Reading a module binding is pure exactly when it stays unchanged."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("write", [False, True])
def test_module_read_in_a_callback(tmp_path: Path, write: bool) -> None:
    source = """let values: list[int32] = [3]
fn read(i: int32) -> int32:
    return values.get(i)
fn select() -> (Callable[int32, int32] & {}):
    return read
fn main():
    let f = select()
    print(f(0))
"""
    if write:
        source += "    values.append(5)\n"
    result = run_program(tmp_path, source, capture_native_output=True)
    if write:
        assert result.returncode != 0
        assert "E0393" in result.stderr
        assert "'read' is not pure" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "3\n"
