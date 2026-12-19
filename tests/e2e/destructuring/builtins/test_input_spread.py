"""Builtin spread coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_input_evaluates_empty_spreads_left_to_right(tmp_path):
    run_asan(
        tmp_path,
        """fn empty(value: int32) -> tuple[]:
    print(value)
    return ()
fn main() -> None:
    let result = input(...empty(1), ...empty(2))
    print(result)
""",
        "1\n2\n\n",
    )


def test_input_reads_after_evaluating_empty_spread(tmp_path):
    result = run_program(
        tmp_path,
        """fn empty() -> tuple[]:
    print(input())
    return ()
fn main() -> None:
    print(input(...empty()))
""",
        capture_native_output=True,
        input_data="first\nsecond\n",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "first\nsecond\n"
