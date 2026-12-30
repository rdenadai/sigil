"""Purity of explicit lambdas, captured scalars and reassigned local functions."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

ROUTINES = """fn twice(x: int32) -> int32:
    return x * 2
fn noisy(x: int32) -> int32:
    print(x)
    return x
fn apply(f: Callable[int32, int32] & {}) -> int32:
    return f(3)
fn main() -> None:
"""


@pytest.mark.parametrize(
    "statements",
    [
        "let n = 3\n    print(apply(lambda x => x + n))",
        "let f = lambda x: int32 -> int32 & {} => x * 2\n    print(apply(f))",
        "let f = twice\n    f := twice\n    print(apply(f))",
    ],
)
def test_pure_callback_values(tmp_path: Path, statements: str) -> None:
    result = run_program(tmp_path, f"{ROUTINES}    {statements}\n", capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "6\n"


@pytest.mark.parametrize(
    ("statements", "code", "detail"),
    [
        (
            "let g = lambda x: int32 -> int32 & {} => noisy(x)",
            "E0390",
            "The lambda is declared pure but calls 'noisy', which prints",
        ),
        ("let f = twice\n    f := noisy\n    print(apply(f))", "E0393", "'f' is not pure: it prints"),
    ],
)
def test_impure_callback_values(tmp_path: Path, statements: str, code: str, detail: str) -> None:
    result = run_program(tmp_path, f"{ROUTINES}    {statements}\n", capture_native_output=True)
    assert result.returncode != 0
    assert code in result.stderr
    assert detail in result.stderr
