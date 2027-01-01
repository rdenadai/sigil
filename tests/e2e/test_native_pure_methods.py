"""Purity belongs to a bound method value, including a temporary receiver."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("method", ["more", "loud"])
def test_methods_as_pure_arguments(tmp_path: Path, method: str) -> None:
    source = f"""class Sum:
    pub pure fn more(self, value: int64) -> int64:
        return value + 1
    pub fn loud(self, value: int64) -> int64:
        print(value)
        return value
pure fn change(value: int64, by: Callable[int64, int64] & {{}}) -> int64:
    return by(value)
fn main() -> None:
    print(change(1, Sum().{method}))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if method == "more":
        assert result.returncode == 0, result.stderr
        assert result.stdout == "2\n"
    else:
        assert result.returncode != 0
        assert "E0393" in result.stderr
        assert "This function is not pure: it calls 'Sum.loud', which prints" in result.stderr
