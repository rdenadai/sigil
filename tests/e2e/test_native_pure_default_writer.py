"""A function can change a module variable through an omitted argument."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("change", [False, True])
def test_module_alias_in_a_default_argument(tmp_path: Path, change: bool) -> None:
    body = "values.append(2)" if change else "print(values.len())"
    source = f"""let shared: list[int32] = [1]
pure fn count() -> int64:
    return shared.len()
fn take(values: list[int32] = shared) -> None:
    {body}
fn main() -> None:
    take()
    print(count())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if change:
        assert result.returncode != 0
        assert "E0392" in result.stderr
        assert "It changes at line 5" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "1\n1\n"
