"""Pipeline spread coverage for docs/examples/02-intermediate/18-destructuring.sl."""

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


def test_reduce_preserves_borrowed_seed_across_later_spread(tmp_path):
    run_asan(
        tmp_path,
        """let seed = `old {1}`
fn keep(total: string, value: int32) -> string:
    return total
fn change() -> tuple[Callable[string, int32, string]]:
    seed := `new {2}`
    return (keep,)
fn main() -> None:
    let result: Result[string, PipelineError] = reduce([1], seed, ...change())
    let expected: Result[string, PipelineError] = Ok(`old {1}`)
    print(result == expected)
    print(seed)
""",
        "true\nnew 2\n",
    )


def test_reduce_releases_seed_when_later_spread_propagates_error(tmp_path):
    run_asan(
        tmp_path,
        """let seed = `old {1}`
fn fail() -> Result[tuple[Callable[string, int32, string]], string]:
    seed := `new {2}`
    return Err(`failed {3}`)
fn run() -> Result[None, string]:
    let result = reduce([1], seed, ...(try fail()))
    return Ok(None)
fn main() -> None:
    let result = run()
    let expected: Result[None, string] = Err(`failed {3}`)
    print(result == expected)
    print(seed)
""",
        "true\nnew 2\n",
    )


def test_take_preserves_borrowed_iterator_across_later_spread(tmp_path):
    run_asan(
        tmp_path,
        """let cursor = iter([1, 2])
fn change() -> tuple[int32]:
    cursor := iter([3, 4])
    return (1,)
fn main() -> None:
    let result = to_list(take(cursor, ...change()))
    let expected: Result[list[int32], PipelineError] = Ok([1])
    print(result == expected)
""",
        "true\n",
    )


def test_take_releases_borrowed_iterator_when_spread_propagates_error(tmp_path):
    run_asan(
        tmp_path,
        """let cursor = iter([1, 2])
fn fail() -> Result[tuple[int32], string]:
    cursor := iter([3, 4])
    return Err(`failed {1}`)
fn run() -> Result[None, string]:
    let result = take(cursor, ...(try fail()))
    return Ok(None)
fn main() -> None:
    let result = run()
    let expected: Result[None, string] = Err(`failed {1}`)
    print(result == expected)
""",
        "true\n",
    )
