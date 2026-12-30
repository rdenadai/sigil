"""Callback proofs while the lambda still belongs to the expression tree."""

import os
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("noisy", [False, True])
def test_comptime_passes_a_proven_lambda_to_a_pure_slot(tmp_path: Path, noisy: bool) -> None:
    body = "loud(n)" if noisy else "n + 1"
    source = """fn loud(n: int64) -> int64:
    print(n)
    return n
fn ap(g: Callable[int64, int64] & {}, n: int64) -> int64:
    return g(n)
fn f() -> int64:
    const n: int64 = 3
    return comptime ap(lambda n: int64 => BODY, n)
fn main() -> None:
    print(f())
""".replace("BODY", body)
    result = run_program(tmp_path, source, capture_native_output=True)
    if noisy:
        assert result.returncode != 0
        # The standalone evaluator observes the effect at the comptime site.
        # The bootstrap reaches the same rejection through the callback proof.
        if os.environ.get("SIGIL_STANDALONE_E2E"):
            assert "E0406" in result.stderr
            assert "this comptime expression can perform an effect" in result.stderr
        else:
            assert "E0405" in result.stderr
            assert "This function is not pure: it calls 'loud', which prints" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "4\n"
