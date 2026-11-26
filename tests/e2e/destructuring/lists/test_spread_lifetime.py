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


def test_annotated_list_spread_accepts_empty_operand(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let values: list[int32] = [...[], 1]
    print(values)
""",
        "[1]\n",
    )


def test_list_spread_accepts_mixed_width_sources(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let narrow: list[int32] = [1]
    let wide: list[int64] = [2147483648]
    let values: list[int64] = [...narrow, ...wide]
    print(values.get(0))
    print(values.get(1))
""",
        "1\n2147483648\n",
    )


def test_list_spread_releases_partial_result_when_element_fails(tmp_path):
    run_asan(
        tmp_path,
        """fn fail() -> Result[string, string]:
    return Err(`failed {1}`)
fn run() -> Result[None, string]:
    let source = [`first {2}`]
    let result = [...source, try fail()]
    return Ok(None)
fn main() -> None:
    let result = run()
    let expected: Result[None, string] = Err(`failed {1}`)
    print(result == expected)
""",
        "true\n",
    )


def test_list_spread_releases_partial_result_when_spread_fails(tmp_path):
    run_asan(
        tmp_path,
        """fn fail() -> Result[list[string], string]:
    return Err(`failed {1}`)
fn run() -> Result[None, string]:
    let result = [`first {2}`, ...(try fail())]
    return Ok(None)
fn main() -> None:
    let result = run()
    let expected: Result[None, string] = Err(`failed {1}`)
    print(result == expected)
""",
        "true\n",
    )


def test_list_spread_widens_source_elements(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source: list[int32] = [-1, 2]
    let result: list[int64] = [...source]
    print(result)
""",
        "[-1, 2]\n",
    )


def test_list_spread_converts_integer_source_to_float(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source: list[int32] = [1, 2]
    let result: list[float64] = [...source]
    print(result)
""",
        "[1, 2]\n",
    )


@pytest.mark.parametrize("element", ["int32", "int64"])
def test_spread_releases_list_returned_by_method(tmp_path, element):
    run_asan(
        tmp_path,
        f"""class Source:
    pub fn values(self) -> list[int32]:
        return [1, 2]
fn main() -> None:
    let source = Source()
    let result: list[{element}] = [...source.values()]
    print(result)
""",
        "[1, 2]\n",
    )


def test_call_spread_releases_tuple_returned_by_method(tmp_path):
    run_asan(
        tmp_path,
        """class Source:
    pub fn values(self) -> tuple[string]:
        return (`hello {42}`,)
fn display(value: string) -> None:
    print(value)
    return None
fn main() -> None:
    let source = Source()
    display(...source.values())
""",
        "hello 42\n",
    )


def test_builtin_spread_releases_tuple_returned_by_method(tmp_path):
    run_asan(
        tmp_path,
        """class Source:
    pub fn values(self) -> tuple[string]:
        return (`hello {42}`,)
fn main() -> None:
    let source = Source()
    print(...source.values())
""",
        "hello 42\n",
    )


def test_assignment_wraps_and_converts_nested_list(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source: list[list[int32]] = [[1]]
    let target: list[Option[list[float32]]] = [None]
    (target,) := (source,)
    let values = target.get(0) ?? [0.0]
    print(values.get(0) == 1.0)
""",
        "true\n",
    )


def test_list_spread_converts_nested_map(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source: list[map[int32, int32]] = [{1: 1}]
    let result: list[map[int32, float32]] = [...source]
    let value = result.get(0)
    print(value.get(1, 0.0) == 1.0)
""",
        "true\n",
    )


def test_list_spread_converts_optional_map(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let item: Option[map[int32, int32]] = {1: 1}
    let source: list[Option[map[int32, int32]]] = [item]
    let target: list[Option[map[int32, float32]]] = [...source]
    let selected = target.get(0) ?? {1: 0.0}
    print(selected.get(1, 0.0) == 1.0)
""",
        "true\n",
    )


def test_generic_list_match_with_rest_uses_specialized_types(tmp_path):
    run_asan(
        tmp_path,
        """fn first[T](items: list[T], fallback: T) -> T:
    return match items:
        [head, ..._] => head
        _ => fallback
fn main() -> None:
    print(first([1, 2], 0))
""",
        "1\n",
    )


def test_spread_list_coerces_explicit_numeric_identifier(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let floats: list[float64] = [1.0]
    let count = 2
    let result = [...floats, count]
    let expected: float64 = 2.0
    print(result.get(1) == expected)
""",
        "true\n",
    )


def test_assignment_widens_list_of_junctions_without_sharing_unowned_handles(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source: list[any[int32, int32]] = [any(1, 2)]
    let target: list[any[int64, int64]] = []
    (target,) := (source,)
    let result = target.get(0)
    print(result)
""",
        "any(1, 2)\n",
    )


def test_list_spread_converts_nested_list_element_layout(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let source: list[list[int32]] = [[1]]
    let result: list[list[float32]] = [...source]
    let values = result.get(0)
    print(values.get(0) == 1.0)
""",
        "true\n",
    )
