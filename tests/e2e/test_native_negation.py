"""Native coverage for docs/examples/01-basics/04-operators.sl."""

from __future__ import annotations

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("float_type", ["float32", "float64"])
def test_negation_keeps_the_sign_of_zero(tmp_path, float_type):
    source = f"""fn main() -> None:
    let negative: {float_type} = -0.0
    let zero: {float_type} = 0.0
    let one: {float_type} = 1.0
    print(negative)
    print(one / -zero)
    print(negative == zero)
    print(-one)
    let unique: set[{float_type}] = {{negative, zero}}
    print(unique.len())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "-0\n-inf\ntrue\n-1\n1\n"
