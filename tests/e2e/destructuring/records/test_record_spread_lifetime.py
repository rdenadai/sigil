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


@pytest.mark.parametrize("literal", ["Config { values: source }", "Config { ...expected, values: source }"])
def test_record_construction_snapshots_collection_inside_union(tmp_path, literal):
    run_asan(
        tmp_path,
        """record Config:
    values: union[int32, list[string]]
fn main() -> None:
    let source: list[string] = [`item {1}`]
    let expected = Config { values: [`item {1}`] }
    let result = LITERAL
    let copied = Config { ...result }
    source.append(`item {2}`)
    print(result == expected)
    print(copied == expected)
    print(source)
""".replace("LITERAL", literal),
        "true\ntrue\n[item 1, item 2]\n",
    )


def test_record_spread_override_converts_list_spread_once(tmp_path):
    run_asan(
        tmp_path,
        """record Config:
    values: list[float32]
fn main() -> None:
    let base = Config { values: [0.0] }
    let ints: list[int32] = [1]
    let result = Config { ...base, values: [...ints] }
    print(result.values.get(0) == 1.0)
""",
        "true\n",
    )


def test_plain_record_releases_collection_returned_by_method(tmp_path):
    run_asan(
        tmp_path,
        """record Snapshot:
    value: union[int32, list[string]]
class Source:
    pub fn values(self, number: int32) -> list[string]:
        return [`item {number}`]
fn main() -> None:
    let source = Source()
    let result = Snapshot { value: source.values(42) }
    let expected = Snapshot { value: ['item 42'] }
    print(result == expected)
""",
        "true\n",
    )


def test_record_spread_freezes_fields_before_later_side_effect(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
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
""",
        "old 1\nreplacement 5\nnew 3\n",
    )


def test_record_spread_releases_frozen_fields_when_override_fails(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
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
""",
        "true\nnew 3\n",
    )


def test_record_spread_releases_method_result(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    value: string
class Source:
    pub fn value(self) -> Box:
        return Box { value: `hello {42}` }
fn main() -> None:
    let source = Source()
    let result = Box { ...source.value() }
    print(result.value)
""",
        "hello 42\n",
    )


def test_record_spread_coerces_explicit_numeric_identifier(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    value: float64
fn main() -> None:
    let base = Box { value: 1.0 }
    let count = 2
    let result = Box { ...base, value: count }
    let expected: float64 = 2.0
    print(result.value == expected)
""",
        "true\n",
    )


def test_record_spread_converts_explicit_list_field_layout(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    value: list[float32]
fn main() -> None:
    let base = Box { value: [0.0] }
    let source: list[int32] = [1]
    let result = Box { ...base, value: source }
    print(result.value.get(0) == 1.0)
""",
        "true\n",
    )
