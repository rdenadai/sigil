"""Builtin spread coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import shutil
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
    pytest.mark.skipif(
        sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
    ),
]


def test_print_mixed_spreads_preserve_order_and_managed_value(tmp_path):
    run_asan(
        tmp_path,
        """fn empty(value: int32) -> tuple[]:
    print(value)
    return ()
fn message() -> tuple[string]:
    print(2)
    return (`message {3}`,)
fn main() -> None:
    print(...empty(1), ...message(), ...empty(4))
""",
        "1\n2\n4\nmessage 3\n",
    )


def test_print_preserves_borrowed_argument_across_later_spread(tmp_path):
    run_asan(
        tmp_path,
        """let text = `old {1}`
fn change() -> tuple[]:
    text := `new {2}`
    return ()
fn main() -> None:
    print(text, ...change())
    print(text)
""",
        "old 1\nnew 2\n",
    )


def test_print_mixed_spreads_support_collections_and_junctions(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let empty = ()
    print(...empty, [1, 2])
    print(any(1, 2), ...empty)
""",
        "[1, 2]\nany(1, 2)\n",
    )


def test_print_mixed_spreads_extracts_junction(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let empty = ()
    let values = (any(1, 2),)
    print(...empty, ...values)
""",
        "any(1, 2)\n",
    )


def test_print_single_spread_extracts_junction(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let values = (any(1, 2),)
    print(...values)
""",
        "any(1, 2)\n",
    )


def test_print_releases_earlier_argument_when_spread_propagates_error(tmp_path):
    run_asan(
        tmp_path,
        """fn fail() -> Result[tuple[], string]:
    return Err(`failure {1}`)
fn run() -> Result[None, string]:
    print(`temporary {2}`, ...(try fail()))
    return Ok(None)
fn main() -> None:
    let result = run()
    let expected: Result[None, string] = Err(`failure {1}`)
    print(result == expected)
""",
        "true\n",
    )
