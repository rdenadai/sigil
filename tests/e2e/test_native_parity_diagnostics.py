"""#813: diagnostics of the native compiler where it differed from the reference."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, NATIVE_ONLY, compile_program


# Coverage: docs/examples/01-basics/02-variables.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP, NATIVE_ONLY]


@pytest.mark.parametrize("found", [")", ",", ":"])
def test_a_token_that_starts_no_value_after_return_is_reported_at_the_end_of_line(tmp_path: Path, found: str) -> None:
    program = tmp_path / "stray.sl"
    program.write_text(f"fn main():\n    return {found}\n")
    result = compile_program(program, tmp_path / "build")
    assert result.returncode != 0
    assert "E0388" in result.stderr, result.stderr
    assert f"but got '{found}'" in result.stderr, result.stderr
