"""Record spread coverage for docs/examples/02-intermediate/18-destructuring.sl."""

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


def test_record_spread_freezes_fields_before_later_side_effect(tmp_path):
    run_asan(tmp_path, """record Box:
    first: string
    second: string
let base = Box { first: `old {1}`, second: `old {2}` }
fn change() -> string:
    base := Box { first: `new {3}`, second: `new {4}` }
    return `replacement {5}`
fn main() -> None:
    let result = Box { ...base, second: change() }
    print(result.first)
    print(result.second)
    print(base.first)
""", "old 1\nreplacement 5\nnew 3\n")


def test_record_spread_releases_frozen_fields_when_override_fails(tmp_path):
    run_asan(tmp_path, """record Box:
    first: string
    second: string
let base = Box { first: `old {1}`, second: `old {2}` }
fn fail() -> Result[string, string]:
    base := Box { first: `new {3}`, second: `new {4}` }
    return Err(`failed {5}`)
fn run() -> Result[None, string]:
    let result = Box { ...base, second: try fail() }
    return Ok(None)
fn main() -> None:
    let result = run()
    let expected: Result[None, string] = Err(`failed {5}`)
    print(result == expected)
    print(base.first)
""", "true\nnew 3\n")
