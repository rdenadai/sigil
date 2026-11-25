"""List spread coverage for docs/examples/02-intermediate/18-destructuring.sl."""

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


def test_list_spread_releases_partial_result_when_element_fails(tmp_path):
    run_asan(tmp_path, """fn fail() -> Result[string, string]:
    return Err(`failed {1}`)
fn run() -> Result[None, string]:
    let source = [`first {2}`]
    let result = [...source, try fail()]
    return Ok(None)
fn main() -> None:
    let result = run()
    let expected: Result[None, string] = Err(`failed {1}`)
    print(result == expected)
""", "true\n")


def test_list_spread_releases_partial_result_when_spread_fails(tmp_path):
    run_asan(tmp_path, """fn fail() -> Result[list[string], string]:
    return Err(`failed {1}`)
fn run() -> Result[None, string]:
    let result = [`first {2}`, ...(try fail())]
    return Ok(None)
fn main() -> None:
    let result = run()
    let expected: Result[None, string] = Err(`failed {1}`)
    print(result == expected)
""", "true\n")


def test_list_spread_widens_source_elements(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let source: list[int32] = [-1, 2]
    let result: list[int64] = [...source]
    print(result)
""", "[-1, 2]\n")


def test_list_spread_converts_integer_source_to_float(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let source: list[int32] = [1, 2]
    let result: list[float64] = [...source]
    print(result)
""", "[1, 2]\n")
